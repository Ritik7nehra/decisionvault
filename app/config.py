from __future__ import annotations

import logging
from functools import lru_cache
from typing import Literal

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    app_name: str = "DecisionVault"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = ""
    # Optional: a private s3://bucket/key holding the connection string, for deployments
    # that should not keep it in the function's environment.
    database_url_s3: str = ""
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

    # US dollars per million tokens, used only to estimate model cost. The defaults are the
    # Amazon Bedrock on-demand prices for Nova 2 Lite and Titan Text Embeddings V2 in
    # us-east-2 (AWS Price List API, December 2026). Change them with the model or Region.
    price_input_per_million: float = Field(default=0.33, ge=0)
    price_output_per_million: float = Field(default=2.75, ge=0)
    price_embedding_per_million: float = Field(default=0.02, ge=0)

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


def read_private_s3_text(uri: str) -> str:
    """Return the object's text, or "" if it cannot be read yet."""
    bucket, _, key = uri.removeprefix("s3://").partition("/")
    try:
        body = boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    except (BotoCoreError, ClientError) as exc:
        logging.getLogger("decisionvault").warning(
            "Could not read DATABASE_URL_S3 (%s)", exc.__class__.__name__
        )
        return ""
    return body.decode("utf-8").strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    if not settings.database_url and settings.database_url_s3:
        settings.database_url = read_private_s3_text(settings.database_url_s3)
    return settings
