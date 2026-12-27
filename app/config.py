from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    app_name: str = "DecisionVault"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = ""
    db_pool_max_size: int = Field(default=4, ge=1, le=20)
    db_transaction_retries: int = Field(default=4, ge=1, le=10)

    ai_mode: Literal["bedrock", "deterministic"] = "bedrock"
    aws_region: str = Field(
        default="us-east-1",
        validation_alias=AliasChoices("BEDROCK_REGION", "AWS_REGION"),
    )
    bedrock_chat_model_id: str = "us.amazon.nova-2-lite-v1:0"
    bedrock_embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    embedding_dimension: int = Field(default=256, ge=32, le=4096)
    memory_top_k: int = Field(default=5, ge=1, le=12)
    conversation_history_limit: int = Field(default=10, ge=2, le=30)

    cockroach_mcp_url: str = "https://cockroachlabs.cloud/mcp"
    cockroach_mcp_api_key: str = ""
    cockroach_cluster_id: str = ""
    cockroach_database: str = "defaultdb"
    # Off by default: the endpoint has no authentication and reports cluster metadata.
    mcp_inspector_enabled: bool = False

    # Each chat turn costs a model call, so both caps bound spend on a public demo.
    chat_limit_per_workspace_hourly: int = Field(default=30, ge=1)
    chat_limit_daily: int = Field(default=500, ge=1)

    cors_origins: str = "http://localhost:8000,http://127.0.0.1:8000"
    request_max_chars: int = Field(default=6000, ge=500, le=50000)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.upper().strip()

    @property
    def cors_origin_list(self) -> list[str]:
        values = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        return values or ["http://localhost:8000"]

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url.strip())

    @property
    def mcp_configured(self) -> bool:
        return bool(
            self.mcp_inspector_enabled
            and self.cockroach_mcp_api_key.strip()
            and self.cockroach_cluster_id.strip()
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
