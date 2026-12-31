from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "Social Radar API"
    app_version: str = "0.1.0"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_host: str = "localhost"
    database_port: int = 5432
    database_user: str = "postgres"
    database_password: SecretStr = Field(min_length=1)
    database_name: str = "radar"
    cors_origins: list[str] = ["http://localhost:3000"]

    ptt_enabled: bool = False
    ptt_base_url: Literal["https://www.ptt.cc"] = "https://www.ptt.cc"
    ptt_initial_post_limit: int = Field(default=10, ge=1, le=30)
    ptt_max_posts_per_run: int = Field(default=30, ge=1, le=30)
    ptt_max_index_pages: int = Field(default=3, ge=1, le=3)
    ptt_request_interval_seconds: float = Field(default=3, ge=3)
    ptt_request_timeout_seconds: float = Field(default=10, gt=0)
    ptt_max_retries: int = Field(default=2, ge=0, le=2)
    ptt_concurrency: int = Field(default=1, ge=1, le=1)
    ptt_retention_days: int = Field(default=7, ge=1, le=7)
    author_pseudonym_secret: SecretStr = SecretStr("")

    @property
    def url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.database_user,
            password=self.database_password.get_secret_value(),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
