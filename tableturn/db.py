"""Engine, sessions, and dialect-aware append-only event triggers for SQLite and PostgreSQL."""

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base

SQLITE_EVENT_TRIGGERS = [
    (
        "CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events "
        "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;"
    ),
    (
        "CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events "
        "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;"
    ),
]

POSTGRES_EVENT_TRIGGERS = [
    """
    CREATE OR REPLACE FUNCTION prevent_events_mutation() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'events are append-only';
    END;
    $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS events_no_update ON events;",
    (
        "CREATE TRIGGER events_no_update BEFORE UPDATE ON events "
        "FOR EACH ROW EXECUTE FUNCTION prevent_events_mutation();"
    ),
    "DROP TRIGGER IF EXISTS events_no_delete ON events;",
    (
        "CREATE TRIGGER events_no_delete BEFORE DELETE ON events "
        "FOR EACH ROW EXECUTE FUNCTION prevent_events_mutation();"
    ),
]


def normalize_database_url(database_url: str) -> str:
    url = database_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]

    if url.startswith("postgresql+psycopg://"):
        is_local = any(host in url for host in ("@localhost", "@127.0.0.1", "@db:", "@postgres:"))
        if not is_local and "sslmode=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode=require"
    return url


def make_engine(database_url: str) -> Engine:
    normalized = normalize_database_url(database_url)
    is_sqlite = normalized.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    kwargs = {"connect_args": connect_args, "pool_pre_ping": True}
    if not is_sqlite:
        kwargs["pool_recycle"] = 300
    engine = create_engine(normalized, **kwargs)
    if normalized.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _record):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def install_event_triggers(conn: Connection, dialect_name: str) -> None:
    if dialect_name == "sqlite":
        for ddl in SQLITE_EVENT_TRIGGERS:
            conn.execute(text(ddl))
    elif dialect_name == "postgresql":
        for ddl in POSTGRES_EVENT_TRIGGERS:
            conn.execute(text(ddl))


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        install_event_triggers(conn, engine.dialect.name)


def make_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def ping(session: Session) -> None:
    """Database connectivity probe."""
    session.execute(text("SELECT 1"))
