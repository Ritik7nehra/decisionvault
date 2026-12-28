from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.orchestration.catalog import DEFAULT_SCOPES, PROJECT_KEY


def secure_url(url: str) -> bool:
    """https, or plain http to this machine only."""
    parsed = urlsplit(url)
    if parsed.scheme == "https":
        return bool(parsed.hostname)
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}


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

    # Orchestration. "rules" writes the plan itself; "model" asks Bedrock to. With AI_MODE=bedrock
    # both still pay to check the goal against the approved decisions.
    orchestration_planner: Literal["rules", "model"] = "rules"
    # What agents may do, as "system:action" scopes. Spending (erp:write) is left out.
    connector_scopes: str = DEFAULT_SCOPES
    email_allowed_domains: str = "example.com"
    orchestration_limit_per_workspace_hourly: int = Field(default=20, ge=1)
    orchestration_limit_daily: int = Field(default=200, ge=1)
    # Longer than any request can run, so a task still "running" after this was interrupted.
    orchestration_stale_task_seconds: int = Field(default=120, ge=0)

    # The one real connector, Jira Cloud. Off unless JIRA_BASE_URL is set. It may touch one
    # project, and only for the one workspace named here; other workspaces stay simulated.
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: SecretStr = SecretStr("")
    # Or the name of an AWS Secrets Manager secret holding the token.
    jira_api_token_secret: str = ""
    jira_project: str = ""
    jira_issue_type: str = "Task"
    jira_workspace_id: UUID | None = None

    # Keys handed to members stop working after this long.
    member_key_days: int = Field(default=90, ge=1, le=365)

    # Optional sign-in with an OpenID Connect provider. Leave the issuer empty to do without:
    # local development needs no provider. The secret is only for providers that insist on one.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    session_hours: int = Field(default=8, ge=1, le=24)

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

    @model_validator(mode="after")
    def model_planner_needs_a_model(self):
        if self.orchestration_planner == "model" and self.ai_mode != "bedrock":
            raise ValueError("ORCHESTRATION_PLANNER=model needs AI_MODE=bedrock")
        return self

    @field_validator("jira_workspace_id", mode="before")
    @classmethod
    def empty_means_unset(cls, value: object) -> object:
        return value or None

    @model_validator(mode="after")
    def jira_is_complete(self):
        if not self.jira_base_url:
            return self
        if not (self.jira_email and self.jira_project and self.jira_workspace_id
                and (self.jira_api_token.get_secret_value() or self.jira_api_token_secret)):
            raise ValueError(
                "JIRA_BASE_URL needs JIRA_EMAIL, JIRA_PROJECT, JIRA_WORKSPACE_ID and "
                "JIRA_API_TOKEN or JIRA_API_TOKEN_SECRET"
            )
        host = urlsplit(self.jira_base_url).hostname or ""
        atlassian = host == "api.atlassian.com" or host.endswith(".atlassian.net")
        if not secure_url(self.jira_base_url) or not (
            atlassian or host in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("JIRA_BASE_URL must be your https://…atlassian.net address")
        if not re.fullmatch(PROJECT_KEY, self.jira_project):
            raise ValueError("JIRA_PROJECT must be a project key such as KAN")
        return self

    @model_validator(mode="after")
    def sign_in_is_complete(self):
        if not self.oidc_issuer:
            return self
        if not (self.oidc_client_id and self.oidc_redirect_uri):
            raise ValueError("OIDC_ISSUER needs OIDC_CLIENT_ID and OIDC_REDIRECT_URI")
        for name in ("oidc_issuer", "oidc_redirect_uri"):
            if not secure_url(getattr(self, name)):
                raise ValueError(f"{name.upper()} must use https (http only for localhost)")
        return self

    @property
    def connector_scope_set(self) -> frozenset[str]:
        return frozenset(item.strip() for item in self.connector_scopes.split(",") if item.strip())

    @property
    def email_domain_set(self) -> frozenset[str]:
        items = self.email_allowed_domains.split(",")
        return frozenset(item.strip().lower() for item in items if item.strip())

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
