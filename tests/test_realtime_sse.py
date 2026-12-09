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
