"""Phase 3 workflow & edge-case tests: notes, assign->seat lifecycle, edit/cancel/no-show, guest code,
paginated audit log, manager analytics, editable settings, and concurrent table assignment."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from tableturn.app import create_app
from tableturn.clock import get_clock
from tests.conftest import join, make_settings


def test_assign_then_confirm_seat_lifecycle_and_illegal_transitions(client, clock):
    joined = client.post("/waitlist", json={"name": "Deshmukh", "covers": 4, "notes": "High chair needed"}).json()
    assert joined["notes"] == "High chair needed"
    assert len(joined["guest_code"]) == 8

    # Assign table T11 (waiting -> assigned)
    assigned = client.post("/seatings/assign", json={"party_id": joined["party_id"], "table": "T11"})
    assert assigned.status_code == 201
    sid = assigned.json()["seating_id"]

    t11 = client.get("/branches/Baner/tables/T11").json()
    assert t11["state"] == "assigned" and t11["party_id"] == joined["party_id"]

    # Illegal: cannot leave before seated
    bad_leave = client.post(f"/seatings/{sid}/leave")
    assert bad_leave.status_code == 409 and bad_leave.json()["type"] == "/errors/not-seated-yet"

    # Confirm seated 12 minutes later (assigned -> seated)
    clock.advance(minutes=12)
    seated = client.post(f"/seatings/{sid}/seat")
    assert seated.status_code == 200
    assert seated.json()["waited_minutes"] == 12

    # Illegal: confirm seat again
    again = client.post(f"/seatings/{sid}/seat")
    assert again.status_code == 409 and again.json()["type"] == "/errors/already-seated"

    # Leave & clear
    clock.advance(minutes=30)
    assert client.post(f"/seatings/{sid}/leave").status_code == 200
    assert client.post(f"/seatings/{sid}/clear").status_code == 200
    assert client.get("/branches/Baner/tables/T11").json()["state"] == "free"


def test_edit_cancel_and_no_show_workflows(client):
    p1 = join(client, 2, name="Patil")
    p2 = join(client, 4, name="Joshi")

    # Edit waiting party
    edited = client.patch(
        f"/parties/{p1['party_id']}", json={"name": "Patil Family", "covers": 4, "notes": "Window preferred"}
    )
    assert edited.status_code == 200
    assert edited.json()["name"] == "Patil Family" and edited.json()["covers"] == 4
    assert edited.json()["notes"] == "Window preferred"

    # Cannot edit covers beyond max_covers
    too_big = client.patch(f"/parties/{p1['party_id']}", json={"covers": 9})
    assert too_big.status_code == 400 and too_big.json()["type"] == "/errors/party-too-big"

    # Assign p2 then mark no_show -> releases T11 back to free
    client.post("/seatings/assign", json={"party_id": p2["party_id"], "table": "T11"})
    assert client.get("/branches/Baner/tables/T11").json()["state"] == "assigned"
    ns = client.post(f"/parties/{p2['party_id']}/no-show")
    assert ns.status_code == 200 and ns.json()["state"] == "no_show"
    assert client.get("/branches/Baner/tables/T11").json()["state"] == "free"

    # Cancel p1 -> state cancelled; second cancel refused
    cancelled = client.post(f"/parties/{p1['party_id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
    again = client.post(f"/parties/{p1['party_id']}/cancel")
    assert again.status_code == 409 and again.json()["type"] == "/errors/invalid-transition"


def test_guest_code_lookup_hides_phone_and_computes_queue_position(client):
    p1 = client.post("/waitlist", json={"name": "Apte", "covers": 2, "phone": "+919876543210"}).json()
    p2 = client.post("/waitlist", json={"name": "Bhosale", "covers": 2}).json()

    g2 = client.get(f"/guest/{p2['guest_code']}")
    assert g2.status_code == 200
    body = g2.json()
    assert body["party_id"] == p2["party_id"]
    assert body["queue_position"] == 2
    assert body["estimated_wait_minutes"] is not None
    assert "9876543210" not in g2.text

    # Seat p1 -> p2 moves to queue_position 1
    client.post("/seatings", json={"party_id": p1["party_id"], "table": "T01"})
    g2_after = client.get(f"/guest/{p2['guest_code']}").json()
    assert g2_after["queue_position"] == 1

    assert client.get("/guest/INVALID99").status_code == 404


def test_event_history_pagination_and_analytics_and_settings(client, clock):
    p1 = join(client, 4, name="Rao")
    p2 = join(client, 2, name="Sen")
    clock.advance(minutes=20)
    s1 = client.post("/seatings", json={"party_id": p1["party_id"], "table": "T11"}).json()
    clock.advance(minutes=45)
    client.post(f"/seatings/{s1['seating_id']}/leave")
    client.post(f"/seatings/{s1['seating_id']}/clear")
    client.post(f"/parties/{p2['party_id']}/no-show")

    # Paginated event log
    ev_page1 = client.get("/events?limit=3&offset=0").json()
    assert ev_page1["total"] >= 6
    assert len(ev_page1["events"]) == 3
    seated_only = client.get("/events?kind=seated").json()
    assert seated_only["total"] == 1 and seated_only["events"][0]["table"] == "T11"

    # Analytics summary
    stats = client.get("/analytics/summary").json()
    assert stats["parties_total"] == 2
    assert stats["parties_served"] == 1
    assert stats["cleared_count"] == 1
    assert stats["no_show_count"] == 1
    assert stats["no_show_rate_pct"] == 50.0
    assert stats["avg_wait_minutes"] == 20.0
    assert stats["avg_quote_delta_minutes"] == -20.0
    assert stats["avg_turn_minutes"] == 45.0
    assert len(stats["busiest_hours"]) == 1

    # Editable settings
    patched = client.patch("/settings", json={"default_quote_minutes": 25, "small_party_upgrade": "always"})
    assert patched.status_code == 200
    assert patched.json()["default_quote_minutes"] == 25
    assert patched.json()["small_party_upgrade"] == "always"
    p3 = join(client, 2, name="NewQuote")
    assert p3["quoted_minutes"] == 25


def test_concurrent_table_assignment_allows_only_one_winner(tmp_path, clock):
    s = make_settings(tmp_path)
    app = create_app(s)
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app) as client:
        tok = client.post("/auth/login", json={"username": "meera", "password": s.demo_host_password}).json()[
            "access_token"
        ]
        client.headers.update({"Authorization": f"Bearer {tok}"})
        p1 = join(client, 2, name="Concurrent1")
        p2 = join(client, 2, name="Concurrent2")

        def seat_t01(pid):
            return client.post("/seatings", json={"party_id": pid, "table": "T01"}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(seat_t01, p1["party_id"])
            f2 = pool.submit(seat_t01, p2["party_id"])
            statuses = sorted([f1.result(), f2.result()])

        assert statuses == [201, 409]
