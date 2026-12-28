from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(default="Demo Workspace", min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if not cleaned:
            raise ValueError("name cannot be blank")
        return cleaned


class WorkspaceCredentials(BaseModel):
    workspace_id: UUID
    workspace_token: str = Field(min_length=20, max_length=256)


class CreateWorkspaceResponse(BaseModel):
    workspace_id: UUID
    workspace_token: str
    name: str
    created_at: datetime


class NewConversationRequest(WorkspaceCredentials):
    label: str | None = Field(default=None, max_length=120)


class NewConversationResponse(BaseModel):
    conversation_id: UUID
    created_at: datetime


class ChatRequest(WorkspaceCredentials):
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=6000)
    # False asks "does this contradict anything?" without writing any memory.
    record_memory: bool = True

    @field_validator("message")
    @classmethod
    def clean_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message cannot be blank")
        return cleaned


class ListMemoriesRequest(WorkspaceCredentials):
    limit: int = Field(default=50, ge=1, le=200)


class UsageRequest(WorkspaceCredentials):
    hours: int = Field(default=24, ge=1, le=720)


class UsageResponse(BaseModel):
    hours: int
    turns: int
    failed_turns: int
    median_latency_ms: int | None
    p95_latency_ms: int | None
    avg_embed_ms: int | None
    avg_search_ms: int | None
    avg_plan_ms: int | None
    input_tokens: int
    output_tokens: int
    embedding_tokens: int
    estimated_model_cost_usd: float


class MemoryAction(BaseModel):
    store: bool = False
    memory_type: Literal["decision", "constraint", "preference", "fact", "task", "none"] = (
        "none"
    )
    subject: str = Field(default="", max_length=160)
    content: str = Field(default="", max_length=2400)
    stance: Literal["adopt", "reject", "neutral"] = "neutral"
    importance: int = Field(default=3, ge=1, le=5)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    conflict_memory_ids: list[str] = Field(default_factory=list)
    supersedes_memory_ids: list[str] = Field(default_factory=list)
    rationale: str = Field(default="", max_length=500)


class AgentPlan(BaseModel):
    assistant_response: str = Field(min_length=1, max_length=5000)
    memory_action: MemoryAction = Field(default_factory=MemoryAction)


class MemoryView(BaseModel):
    id: UUID
    memory_type: str
    subject: str
    content: str
    stance: str
    status: str
    importance: int
    confidence: float
    created_at: datetime
    updated_at: datetime
    superseded_by_id: UUID | None = None
    data_class: str = "internal"
    replaces_memory_ids: list[UUID] = Field(default_factory=list)


class FoundMemory(MemoryView):
    similarity: float
    # "meaning" (vector distance), "words" (full-text match), or both.
    matched_by: list[str] = Field(default_factory=list)


class RetrievedMemory(FoundMemory):
    label: str


class SearchMemoriesRequest(WorkspaceCredentials):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=8, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def clean_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query cannot be blank")
        return cleaned


class MemoryWriteView(BaseModel):
    id: UUID
    memory_type: str
    subject: str
    content: str
    stance: str
    importance: int
    status: Literal["active", "proposed"]
    replaces_memory_ids: list[UUID] = Field(default_factory=list)


class ResolveMemoryRequest(WorkspaceCredentials):
    memory_id: UUID
    approve: bool


class ClassifyMemoryRequest(WorkspaceCredentials):
    memory_id: UUID
    data_class: Literal["public", "internal", "confidential", "restricted"]


class ClassifyMemoryResponse(BaseModel):
    memory_id: UUID
    data_class: str


class ResolveMemoryResponse(BaseModel):
    memory_id: UUID
    status: Literal["active", "rejected"]
    superseded_memory_ids: list[UUID] = Field(default_factory=list)


class ChatResponse(BaseModel):
    conversation_id: UUID
    user_message_id: UUID
    assistant_message_id: UUID
    answer: str
    conflict_detected: bool
    conflicting_memory_ids: list[UUID] = Field(default_factory=list)
    retrieved_memories: list[RetrievedMemory]
    memory_write: MemoryWriteView | None = None
    actions: list[str]
    agent_run_id: UUID
    model_id: str
    latency_ms: int


class PublicConfigResponse(BaseModel):
    app_name: str
    app_env: str
    ai_mode: str
    aws_region: str
    bedrock_chat_model_id: str
    bedrock_embedding_model_id: str
    embedding_dimension: int
    database_configured: bool
    mcp_configured: bool
    mcp_inspector_enabled: bool
    sign_in: bool = False


class HealthResponse(BaseModel):
    status: str
    database_configured: bool
    ai_mode: str
    mcp_configured: bool
    database: dict[str, Any] | None = None


class MCPInspectResponse(BaseModel):
    configured: bool
    protocol_version: str | None = None
    tools: list[str] = Field(default_factory=list)
    database_result: Any | None = None
    tables_result: Any | None = None
    memory_schema_result: Any | None = None
    memory_counts_result: Any | None = None
    errors: list[str] = Field(default_factory=list)
