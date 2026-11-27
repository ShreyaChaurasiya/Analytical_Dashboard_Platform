"""Central application settings loaded from environment or backend/.env."""

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Analytical Dashboard Platform"
    database_url: str = "postgresql+psycopg://postgres:dev-local-password@localhost:5432/analytical_dashboard"
    frontend_origin: str = "http://localhost:3000"
    jwt_secret_key: str = ""
    access_token_expire_minutes: int = 15

    redis_url: str = "redis://localhost:6380/0"
    celery_broker_url: str = "redis://localhost:6380/1"
    celery_result_backend: str = "redis://localhost:6380/2"
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "adp-local"
    minio_secret_key: str = "dev-local-minio-password"
    minio_bucket: str = "adp-files"
    minio_secure: bool = False
    storage_backend: Literal["local", "s3"] = "local"
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "adp_refresh"
    refresh_cookie_secure: bool = False
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    rate_limit_fail_closed: bool = True

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    email_from: str = ""

    @field_validator("smtp_username", mode="before")
    @classmethod
    def trim_smtp_username(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @field_validator("smtp_password", mode="before")
    @classmethod
    def normalize_smtp_password(cls, value: str) -> str:
        return value.replace(" ", "") if isinstance(value, str) else value


settings = Settings()
