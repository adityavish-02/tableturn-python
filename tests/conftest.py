"""Every test gets its own SQLite file, a fixed clock it can move, seeded demo users, and authenticated clients."""

import secrets
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tableturn.app import create_app
from tableturn.clock import FixedClock, get_clock
from tableturn.rate_limit import rate_limiter
from tableturn.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 9, 27, 19, 10, tzinfo=UTC)
_TEST_JWT_SECRET = secrets.token_hex(32)
_TEST_PW_HOST = f"test-host-{secrets.token_hex(6)}"
_TEST_PW_STAFF = f"test-staff-{secrets.token_hex(6)}"
_TEST_PW_MGR = f"test-mgr-{secrets.token_hex(6)}"


def make_settings(tmp_path: Path, **overrides) -> Settings:
    db = (tmp_path / "tableturn-test.db").as_posix()
    values = {
        "environment": "test",
        "database_url": f"sqlite:///{db}",
        "seed_dir": str(ROOT / "seed"),
        "default_quote_minutes": 40,
        "small_party_upgrade": "when_nobody_larger_waits",
        "rate_limit_per_minute": 1000,
        "jwt_secret_key": _TEST_JWT_SECRET,
        "demo_host_password": _TEST_PW_HOST,
        "demo_staff_password": _TEST_PW_STAFF,
        "demo_manager_password": _TEST_PW_MGR,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def login_as(client: TestClient, username: str, password: str) -> str:
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    rate_limiter.clear()
    yield
    rate_limiter.clear()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(T0)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def app(settings, clock):
    app = create_app(settings)
    app.dependency_overrides[get_clock] = lambda: clock
    return app


@pytest.fixture
def anon_client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def client(app, settings):
    """Default authenticated client (signed in as seeded manager 'ravi') for workflow tests."""
    with TestClient(app, raise_server_exceptions=False) as c:
        token = login_as(c, "ravi", settings.demo_manager_password)
        c.headers.update({"Authorization": f"Bearer {token}"})
        yield c


@pytest.fixture
def staff_client(app, settings):
    with TestClient(app, raise_server_exceptions=False) as c:
        token = login_as(c, "joseph", settings.demo_staff_password)
        c.headers.update({"Authorization": f"Bearer {token}"})
        yield c


@pytest.fixture
def host_client(app, settings):
    with TestClient(app, raise_server_exceptions=False) as c:
        token = login_as(c, "meera", settings.demo_host_password)
        c.headers.update({"Authorization": f"Bearer {token}"})
        yield c


@pytest.fixture
def db(app):
    """A fresh session factory for looking at rows the API wrote."""
    return app.state.sessionmaker


def join(client, covers=6, name="Kulkarni", phone=None) -> dict:
    body = {"name": name, "covers": covers}
    if phone:
        body["phone"] = phone
    r = client.post("/waitlist", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def seat(client, party_id: str, table: str):
    return client.post("/seatings", json={"party_id": party_id, "table": table})


def seated(client, covers=6, table="T20") -> dict:
    party = join(client, covers)
    r = seat(client, party["party_id"], table)
    assert r.status_code == 201, r.text
    return r.json()
