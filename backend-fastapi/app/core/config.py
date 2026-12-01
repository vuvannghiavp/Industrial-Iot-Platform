"""
Application settings.

Uses pydantic-settings to read environment variables from .env or system env.
All secrets must come from environment — never hardcode in source code.
"""

from functools import lru_cache
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App metadata ---
    app_name: str = "Smart Home API"
    version: str = "1.0.0"
    debug: bool = False

    @field_validator("debug", mode="before")
    @classmethod
    def normalize_debug_mode(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "production", "prod"}:
                return False
            if normalized in {"development", "dev", "debug"}:
                return True
        return value

    # --- Database (PostgreSQL / TimescaleDB) ---
    postgres_db: str = "smarthome"
    postgres_user: str = "postgres"
    postgres_password: str = "postgres"
    database_host: str = "localhost"
    database_port: int = 5432
    database_url: str | None = None  # override if full URL is provided

    @property
    def DATABASE_URL(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.database_host}:{self.database_port}/{self.postgres_db}"
        )

    # --- Security (JWT + Argon2) ---
    jwt_secret: str = Field(
        default="change-me-in-production-min-32-chars",
        validation_alias=AliasChoices("JWT_SECRET", "JWT_SECRET_KEY"),
    )
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 14

    @field_validator("jwt_secret")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if any(marker in value.lower() for marker in ("replace", "change-me", "generate")):
            raise ValueError("JWT_SECRET must be replaced with a randomly generated secret")
        if len(value) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters long")
        return value

    # --- MQTT (optional, for IoT gateway) ---
    mqtt_enabled: bool = False
    mqtt_topic_prefix: str = "smarthome"
    mqtt_site_id: str = "home-01"
    mqtt_gateway_id: str = "pi-gateway-01"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_keepalive: int = Field(default=60, gt=0)

    # --- CORS ---
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"

    # --- Bootstrap admin ---
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_replace_existing: bool = False
    device_offline_timeout_seconds: int = Field(default=60, gt=0)
    command_timeout_seconds: int = Field(default=15, gt=0, le=300)


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance. Safe to call multiple times."""
    return Settings()
