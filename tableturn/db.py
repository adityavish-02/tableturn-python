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
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://") and "+psycopg" not in database_url:
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


def make_engine(database_url: str) -> Engine:
    normalized = normalize_database_url(database_url)
    connect_args = {"check_same_thread": False} if normalized.startswith("sqlite") else {}
    engine = create_engine(normalized, connect_args=connect_args, pool_pre_ping=True)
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
