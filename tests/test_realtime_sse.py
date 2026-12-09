"""Phase 5 SSE real-time broker, post-commit scoping, replay, and live HTTP stream tests."""

import asyncio
import json

from tableturn.services.realtime import RealtimeBroker, broker, format_sse
from tests.conftest import join


def test_stream_auth_and_guest_code_guards(anon_client):
    assert anon_client.get("/stream/staff").status_code == 401
    assert anon_client.get("/stream/staff?token=invalid-jwt").status_code == 401
    assert anon_client.get("/stream/guest/BADCODE1").status_code == 404


def test_realtime_broker_scoping_and_replay():
    async def run() -> None:
        local = RealtimeBroker(history_size=20)
        staff_sub, _ = local.subscribe()
        guest_sub, _ = local.subscribe(guest_code="AAAABBBB")

        ev1 = local.publish("joined", party_id="W001", guest_code="AAAABBBB", state="waiting")
        ev2 = local.publish("joined", party_id="W002", guest_code="CCCCDDDD", state="waiting")

        m1 = await staff_sub.queue.get()
        m2 = await staff_sub.queue.get()
        assert m1.staff_payload()["party_id"] == "W001"
        assert m2.staff_payload()["party_id"] == "W002"

        g1 = await guest_sub.queue.get()
        g2 = await guest_sub.queue.get()
        assert g1.guest_payload("AAAABBBB") == {
            "id": ev1.id,
            "event": "joined",
            "party_id": "W001",
            "guest_code": "AAAABBBB",
            "state": "waiting",
        }
        # Guest AAAABBBB never receives W002 or CCCCDDDD when another party joins
        assert g2.guest_payload("AAAABBBB") == {"id": ev2.id, "event": "queue_updated"}

        local.unsubscribe(staff_sub.sub_id)
        local.unsubscribe(guest_sub.sub_id)

        sub_replay, missed = local.subscribe(last_event_id=ev1.id)
        assert [ev.id for ev in missed] == [ev2.id]
        local.unsubscribe(sub_replay.sub_id)

    asyncio.run(run())


def test_sse_publishes_only_after_successful_commit(client):
    async def verify() -> list[tuple[str, str]]:
        captured: list[tuple[str, str]] = []
        sub, _ = broker.subscribe()
        try:
            p = join(client, 6)
            assert p["party_id"] == "W001"

            bad = client.post("/seatings", json={"party_id": "W001", "table": "T01"})
            assert bad.status_code == 409

            good = client.post("/seatings", json={"party_id": "W001", "table": "T19"})
            assert good.status_code == 201

            await asyncio.sleep(0)
            while not sub.queue.empty():
                ev = sub.queue.get_nowait()
                captured.append((ev.event, json.dumps(ev.staff_payload())))
            return captured
        finally:
            broker.unsubscribe(sub.sub_id)

    events = asyncio.run(verify())
    assert [e[0] for e in events] == ["joined", "seated"]
    assert "T01" not in "".join(e[1] for e in events)
    assert "T19" in events[1][1]
    assert format_sse(1, "floor_changed", {"id": 1}).startswith("id: 1\nevent: floor_changed\n")


def test_sse_generator_delivers_live_and_disconnects_cleanly():
    from tableturn.routers.stream import _sse_generator

    class FakeRequest:
        def __init__(self) -> None:
            self.calls = 0

        async def is_disconnected(self) -> bool:
            self.calls += 1
            return self.calls > 1

    async def scenario() -> list[str]:
        chunks: list[str] = []
        req = FakeRequest()
        gen = _sse_generator(req, guest_code=None, last_event_id=None)
        first = await asyncio.wait_for(anext(gen), timeout=2)
        chunks.append(first)

        broker.publish("joined", party_id="W099", guest_code="LIVE9999", state="waiting")
        ev_chunk = await asyncio.wait_for(anext(gen), timeout=2)
        chunks.append(ev_chunk)
        await gen.aclose()
        return chunks

    chunks = asyncio.run(scenario())
    assert chunks[0] == ": connected\n\n"
    assert '"party_id":"W099"' in chunks[1]


def test_parse_last_event_id_and_format_for_guest_isolation():
    from tableturn.routers.stream import _format_for_subscriber, _parse_last_event_id
    from tableturn.services.realtime import RealtimeEvent

    assert _parse_last_event_id(None) is None
    assert _parse_last_event_id("") is None
    assert _parse_last_event_id("abc") is None
    assert _parse_last_event_id(" 17 ") == 17

    own_ev = RealtimeEvent(id=5, event="seated", party_id="W001", guest_code="GUEST111", table="T04", state="seated")
    other_join = RealtimeEvent(id=6, event="joined", party_id="W002", guest_code="OTHER222", state="waiting")
    other_edit = RealtimeEvent(id=7, event="edited", party_id="W002", guest_code="OTHER222", state="waiting")

    own_sse = _format_for_subscriber(own_ev, "GUEST111")
    assert own_sse is not None and '"table":"T04"' in own_sse and '"guest_code":"GUEST111"' in own_sse

    queue_sse = _format_for_subscriber(other_join, "GUEST111")
    assert queue_sse is not None and "queue_updated" in queue_sse
    assert "W002" not in queue_sse and "OTHER222" not in queue_sse

    # Other party's edits/leaves do not notify unrelated guest streams
    assert _format_for_subscriber(other_edit, "GUEST111") is None


def test_sse_generator_replays_missed_events_and_emits_heartbeat(monkeypatch):
    from tableturn.routers import stream as stream_mod

    monkeypatch.setattr(stream_mod, "_HEARTBEAT_SECONDS", 0.02)

    class FakeRequest:
        def __init__(self) -> None:
            self.checks = 0

        async def is_disconnected(self) -> bool:
            self.checks += 1
            return self.checks >= 3

    async def scenario() -> list[str]:
        anchor = broker.publish("joined", party_id="W101", guest_code="CODE0101", state="waiting")
        missed = broker.publish("assigned", party_id="W101", guest_code="CODE0101", table="T03", state="assigned")
        other = broker.publish("edited", party_id="W999", guest_code="OTHR9999", state="waiting")
        assert other.id > missed.id

        req = FakeRequest()
        gen = stream_mod._sse_generator(req, guest_code="CODE0101", last_event_id=anchor.id)
        items: list[str] = []
        async for chunk in gen:
            items.append(chunk)
        return items

    chunks = asyncio.run(scenario())
    assert chunks[0] == ": connected\n\n"
    assert any('"event":"assigned"' in c and '"table":"T03"' in c for c in chunks)
    assert all("W999" not in c and "OTHR9999" not in c for c in chunks)
    assert ": ping\n\n" in chunks


def test_stream_endpoints_return_sse_response_with_replay_and_auth_checks(app, settings, anon_client):
    from starlette.requests import Request

    from tableturn.routers.stream import guest_stream, staff_stream
    from tests.conftest import login_as

    assert anon_client.get("/stream/staff").status_code == 401
    assert anon_client.get("/stream/staff", headers={"Authorization": "Bearer forged"}).status_code == 401
    assert anon_client.get("/stream/staff?token=forged").status_code == 401

    tok = login_as(anon_client, "meera", settings.demo_host_password)
    party = anon_client.post(
        "/waitlist",
        json={"name": "Rao", "covers": 2},
        headers={"Authorization": f"Bearer {tok}"},
    ).json()
    guest_code = party["guest_code"]

    if True:

        async def call_handlers() -> tuple[str, dict[str, str], str, list[str]]:
            scope = {
                "type": "http",
                "method": "GET",
                "path": "/stream/staff",
                "headers": [],
                "query_string": b"",
            }
            req = Request(scope)
            # Fake immediate disconnect after reading initial chunks
            disconnect_calls = 0

            async def fake_receive():
                nonlocal disconnect_calls
                disconnect_calls += 1
                if disconnect_calls > 1:
                    return {"type": "http.disconnect"}
                await asyncio.sleep(0.05)
                return {"type": "http.request"}

            req._receive = fake_receive

            ev_anchor = broker.publish("joined", party_id="W001", guest_code=guest_code, state="waiting")
            broker.publish("assigned", party_id="W001", guest_code=guest_code, table="T02", state="assigned")

            with app.state.sessionmaker() as session:
                staff_resp = await staff_stream(req, None, last_event_id=str(ev_anchor.id))  # type: ignore[arg-type]
                staff_first = await anext(staff_resp.body_iterator)  # type: ignore[arg-type]
                staff_replay = await anext(staff_resp.body_iterator)  # type: ignore[arg-type]
                await staff_resp.body_iterator.aclose()  # type: ignore[attr-defined]

                guest_resp = await guest_stream(
                    guest_code.lower(),
                    req,
                    session,
                    last_event_id=str(ev_anchor.id),
                )
                guest_first = await anext(guest_resp.body_iterator)  # type: ignore[arg-type]
                guest_replay = await anext(guest_resp.body_iterator)  # type: ignore[arg-type]
                await guest_resp.body_iterator.aclose()  # type: ignore[attr-defined]

                return (
                    staff_resp.media_type or "",
                    dict(staff_resp.headers),
                    f"{staff_first}|{staff_replay}",
                    [str(guest_first), str(guest_replay), guest_resp.media_type or ""],
                )

        s_media, s_hdrs, s_chunks, g_info = asyncio.run(call_handlers())
        assert s_media == "text/event-stream"
        assert s_hdrs.get("x-accel-buffering") == "no"
        assert ": connected" in s_chunks and '"table":"T02"' in s_chunks
        assert g_info[0] == ": connected\n\n" and '"table":"T02"' in g_info[1] and g_info[2] == "text/event-stream"
