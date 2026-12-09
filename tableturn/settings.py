"""One settings object, read once at start-up. Nothing is hard-coded; an env-file can feed it.
Every field here is listed in .env.example."""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Upgrade = Literal["never", "when_nobody_larger_waits", "always"]
Environment = Literal["development", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Environment = "development"
    database_url: str = "sqlite:///./tableturn.db"
    default_quote_minutes: int = 40
    seed_dir: str = "seed"
    host: str = "0.0.0.0"
    port: int = Field(default=8001, ge=1, le=65535)
    small_party_upgrade: Upgrade = "when_nobody_larger_waits"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"

    jwt_secret_key: str = "dev-insecure-change-me-in-production-tableturn-2026"
    jwt_access_ttl_minutes: int = Field(default=30, ge=1, le=1440)
    jwt_refresh_ttl_minutes: int = Field(default=1440, ge=5, le=43200)
    rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)

    seed_demo_users: bool = True
    demo_host_password: str = "meera-demo-pass"
    demo_staff_password: str = "joseph-demo-pass"
    demo_manager_password: str = "ravi-demo-pass"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]
