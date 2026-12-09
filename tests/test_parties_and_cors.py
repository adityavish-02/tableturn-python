"""Tests for GET /parties, live queue_position, CORS allow-list, X-Request-ID, and structured JSON logging."""

import json
import logging

from fastapi.testclient import TestClient

from tableturn.app import create_app
from tableturn.clock import get_clock
from tableturn.logging_config import JsonFormatter
from tests.conftest import join, make_settings, seat


def test_list_parties_newest_first_with_filters_and_queue_position(client):
    p1 = join(client, 6, name="Kulkarni")
    p2 = join(client, 2, name="Shah")
    p3 = join(client, 4, name="Mehta")

    # Initially all 3 waiting: queue positions 1, 2, 3
    r = client.get("/parties")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert [p["party_id"] for p in body["parties"]] == [p3["party_id"], p2["party_id"], p1["party_id"]]
    by_id = {p["party_id"]: p for p in body["parties"]}
    assert by_id[p1["party_id"]]["queue_position"] == 1
    assert by_id[p2["party_id"]]["queue_position"] == 2
    assert by_id[p3["party_id"]]["queue_position"] == 3
    assert len(by_id[p1["party_id"]]["events"]) == 2

    # Seat p1 -> p2 becomes queue_position 1, p3 becomes queue_position 2
    seat(client, p1["party_id"], "T19")
    body2 = client.get("/parties").json()
    by_id2 = {p["party_id"]: p for p in body2["parties"]}
    assert "queue_position" not in by_id2[p1["party_id"]]
    assert by_id2[p1["party_id"]]["table"] == "T19"
    assert by_id2[p2["party_id"]]["queue_position"] == 1
    assert by_id2[p3["party_id"]]["queue_position"] == 2

    # Filter by state & search
    waiting_only = client.get("/parties?state=waiting").json()
    assert waiting_only["total"] == 2
    assert all(p["state"] == "waiting" for p in waiting_only["parties"])

    searched = client.get("/parties?search=shah").json()
    assert searched["total"] == 1 and searched["parties"][0]["party_id"] == p2["party_id"]


def test_cors_allow_list_and_request_id_header(tmp_path, clock):
    app = create_app(make_settings(tmp_path, cors_origins="https://tableturn.example"))
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app) as client:
        allowed = client.get(
            "/healthz", headers={"Origin": "https://tableturn.example", "X-Request-ID": "req-abc-1234"}
        )
        assert allowed.status_code == 200
        assert allowed.headers.get("access-control-allow-origin") == "https://tableturn.example"
        assert allowed.headers.get("x-request-id") == "req-abc-1234"

        disallowed = client.get("/healthz", headers={"Origin": "https://evil.example"})
        assert disallowed.status_code == 200
        assert "access-control-allow-origin" not in disallowed.headers
        assert len(disallowed.headers.get("x-request-id", "")) == 12


def test_json_formatter_outputs_valid_json():
    formatter = JsonFormatter()
    record = logging.LogRecord("tableturn", logging.INFO, __file__, 1, "event kind=%s", ("joined",), None)
    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "tableturn"
    assert parsed["message"] == "event kind=joined"
    assert "timestamp" in parsed and "request_id" in parsed
