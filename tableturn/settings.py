"""One settings object, read once at start-up. Nothing is hard-coded; an env-file can feed it.
Every field here is listed in .env.example."""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Upgrade = Literal["never", "when_nobody_larger_waits", "always"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./tableturn.db"
    default_quote_minutes: int = 40                      # the wait every party is quoted
    seed_dir: str = "seed"
    host: str = "0.0.0.0"                                # bind every interface so the kitchen screen reaches it
    small_party_upgrade: Upgrade = "when_nobody_larger_waits"  # may a party take a table with more seats than covers
    port: int = Field(default=8080, ge=1, le=65535)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]