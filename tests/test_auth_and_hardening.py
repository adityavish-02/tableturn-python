"""Tests for Phase 4: JWT auth, Argon2 password hashing, RBAC, rate limiting, security headers,
Alembic migrations, dual-DB (SQLite + PostgreSQL) append-only event triggers, and observability endpoints."""

import os
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from tableturn.app import create_app
from tableturn.clock import get_clock
from tableturn.db import POSTGRES_EVENT_TRIGGERS, SQLITE_EVENT_TRIGGERS, normalize_database_url
from tableturn.security import hash_password, verify_password
from tests.conftest import ROOT, join, make_settings


def test_argon2_password_hashing_and_verification():
    from tableturn.security import require_jwt_secret
    from tableturn.settings import Settings

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        require_jwt_secret(Settings(_env_file=None, jwt_secret_key=None))
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        require_jwt_secret(Settings(_env_file=None, jwt_secret_key="REPLACE_WITH_SECRET"))

    hashed = hash_password("super-secret-pass")
    assert hashed.startswith("$argon2")
    assert verify_password("super-secret-pass", hashed) is True
    assert verify_password("wrong-pass", hashed) is False


def test_login_refresh_and_user_management(anon_client, client, settings):
    # Invalid login
    bad = anon_client.post("/auth/login", json={"username": "meera", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.headers.get("cache-control") == "no-store"

    # Valid demo logins for Meera (host), Joseph (staff), Ravi (manager)
    for uname, pw, expected_role in [
        ("meera", settings.demo_host_password, "host"),
        ("joseph", settings.demo_staff_password, "staff"),
        ("ravi", settings.demo_manager_password, "manager"),
    ]:
        res = anon_client.post("/auth/login", json={"username": uname, "password": pw})
        assert res.status_code == 200
        body = res.json()
        assert body["user"]["username"] == uname and body["user"]["role"] == expected_role
        me = anon_client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
        assert me.status_code == 200 and me.json()["role"] == expected_role

    # Refresh flow
    ravi = anon_client.post("/auth/login", json={"username": "ravi", "password": settings.demo_manager_password}).json()
    refreshed = anon_client.post("/auth/refresh", json={"refresh_token": ravi["refresh_token"]})
    assert refreshed.status_code == 200 and refreshed.json()["access_token"]

    # Manager creates a new staff user, updates role, and prevents duplicate username
    created = client.post(
        "/users",
        json={"username": "priya", "display_name": "Priya", "role": "staff", "password": "PriyaPassword123"},
    )
    assert created.status_code == 201
    uid = created.json()["id"]
    dup = client.post(
        "/users",
        json={"username": "priya", "display_name": "Priya", "role": "staff", "password": "PriyaPassword123"},
    )
    assert dup.status_code == 409
    patched = client.patch(f"/users/{uid}", json={"role": "host", "is_active": False})
    assert patched.status_code == 200 and patched.json()["role"] == "host" and patched.json()["is_active"] is False
    # Inactive user cannot log in
    assert (
        anon_client.post("/auth/login", json={"username": "priya", "password": "PriyaPassword123"}).status_code == 401
    )


def test_rbac_matrix_enforced_across_endpoints(anon_client, host_client, staff_client, client):
    # Unauthenticated (guest) cannot access staff or manager endpoints
    for method, path in [
        ("GET", "/branches/Baner/tables"),
        ("GET", "/parties"),
        ("POST", "/waitlist"),
        ("POST", "/seatings"),
        ("GET", "/settings"),
        ("PATCH", "/settings"),
        ("GET", "/events"),
        ("GET", "/analytics/summary"),
        ("GET", "/users"),
    ]:
        r = anon_client.request(method, path)
        assert r.status_code == 401, (method, path, r.status_code)

    # Host and staff can operate floor & waitlist & read settings, but get 403 on manager-only endpoints
    for ops in (host_client, staff_client):
        assert ops.get("/branches/Baner/tables").status_code == 200
        assert ops.get("/parties").status_code == 200
        assert ops.get("/settings").status_code == 200
        assert ops.patch("/settings", json={"default_quote_minutes": 25}).status_code == 403
        assert ops.get("/analytics/summary").status_code == 403
        assert ops.get("/events").status_code == 403
        assert ops.get("/users").status_code == 403

    # Manager succeeds on all manager endpoints
    assert client.patch("/settings", json={"default_quote_minutes": 25}).status_code == 200
    assert client.get("/analytics/summary").status_code == 200
    assert client.get("/events").status_code == 200
    assert client.get("/users").status_code == 200


def test_guest_endpoint_is_public_and_rate_limited(tmp_path, clock):
    s = make_settings(tmp_path, rate_limit_per_minute=2)
    app = create_app(s)
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app) as c:
        tok = c.post("/auth/login", json={"username": "meera", "password": s.demo_host_password}).json()["access_token"]
        party = c.post(
            "/waitlist",
            json={"name": "Kale", "covers": 2, "phone": "+919876543210"},
            headers={"Authorization": f"Bearer {tok}"},
        ).json()
        code = party["guest_code"]
        assert c.get(f"/guest/{code}").status_code == 200
        assert c.get(f"/guest/{code}").status_code == 200
        limited = c.get(f"/guest/{code}")
        assert limited.status_code == 429 and limited.json()["type"] == "/errors/rate-limited"


def test_actor_is_recorded_from_authenticated_user(host_client, staff_client, client):
    p = join(host_client, 2, name="ActorTest")
    s = staff_client.post("/seatings", json={"party_id": p["party_id"], "table": "T01"}).json()
    staff_client.post(f"/seatings/{s['seating_id']}/leave")
    staff_client.post(f"/seatings/{s['seating_id']}/clear")
    events = client.get(f"/events?party_id={p['party_id']}").json()["events"]
    actors = {e["kind"]: e["actor"] for e in events}
    assert actors["joined"] == "meera"
    assert actors["seated"] == "joseph"
    assert actors["cleared"] == "joseph"


def test_health_ready_metrics_public_summary_and_security_headers(anon_client):
    h = anon_client.get("/health")
    assert h.status_code == 200 and h.json() == {"status": "ok"}
    assert h.headers.get("x-content-type-options") == "nosniff"
    assert h.headers.get("x-frame-options") == "DENY"

    r = anon_client.get("/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready", "database": "ok"}

    pub = anon_client.get("/public/summary")
    assert pub.status_code == 200 and pub.json()["total_tables"] == 22

    m = anon_client.get("/metrics")
    assert m.status_code == 200 and "tableturn_http_requests_total" in m.text


def test_alembic_upgrade_creates_schema_and_sqlite_triggers(tmp_path):
    db_path = (tmp_path / "alembic-test.db").as_posix()
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        triggers = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'"))}
    assert {"branches", "branch_configs", "users", "tables", "parties", "seatings", "events"} <= tables
    assert {"events_no_update", "events_no_delete"} <= triggers
    assert len(SQLITE_EVENT_TRIGGERS) == 2


def test_postgres_url_normalization_and_trigger_ddl():
    assert normalize_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db?sslmode=require"
    assert (
        normalize_database_url("postgresql://u:p@ep-x.aws.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@ep-x.aws.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("postgresql://u:p@localhost:5432/db") == "postgresql+psycopg://u:p@localhost:5432/db"
    joined = "\n".join(POSTGRES_EVENT_TRIGGERS)
    assert "prevent_events_mutation()" in joined
    assert "BEFORE UPDATE ON events" in joined
    assert "BEFORE DELETE ON events" in joined


def test_append_only_trigger_on_live_postgresql():
    raw_url = os.getenv("TEST_POSTGRES_URL")
    if not raw_url:
        if os.getenv("CI"):
            pytest.fail("TEST_POSTGRES_URL must be set in CI to verify PostgreSQL append-only triggers")
        pytest.skip("No local PostgreSQL/Docker server; runs against Postgres service container in CI")
    pg_url = normalize_database_url(raw_url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url)
    command.upgrade(cfg, "head")

    app = create_app(make_settings(Path("."), database_url=pg_url))
    with TestClient(app) as c:
        tok = c.post(
            "/auth/login", json={"username": "meera", "password": app.state.settings.demo_host_password}
        ).json()["access_token"]
        c.post("/waitlist", json={"name": "PgParty", "covers": 2}, headers={"Authorization": f"Bearer {tok}"})

    with app.state.sessionmaker() as s:
        with pytest.raises(DBAPIError):
            s.execute(text("UPDATE events SET kind = 'hacked'"))
            s.commit()
        s.rollback()
        with pytest.raises(DBAPIError):
            s.execute(text("DELETE FROM events"))
            s.commit()
        s.rollback()
