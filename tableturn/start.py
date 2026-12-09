"""Production entrypoint: apply Alembic migrations, then launch single-worker Uvicorn."""

from pathlib import Path

import uvicorn
from alembic.config import Config

from alembic import command

from .settings import Settings


def run_migrations(alembic_ini: Path | None = None, database_url: str | None = None) -> None:
    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(alembic_ini or (root / "alembic.ini")))
    cfg.set_main_option("script_location", str(root / "alembic"))
    if database_url:
        cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


def main() -> None:
    cfg = Settings()
    run_migrations(database_url=cfg.database_url)
    uvicorn.run("tableturn.app:app", host=cfg.host, port=cfg.port, workers=1)


if __name__ == "__main__":
    main()
