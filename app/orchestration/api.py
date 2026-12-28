"""HTTP endpoints for orchestration. Each takes the workspace token or a member's key."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator

from app.config import get_settings
from app.models import WorkspaceCredentials
from app.orchestration.catalog import describe_catalog
from app.orchestration.jira import TOOLS as JIRA_TOOLS
from app.orchestration.service import OrchestrationService, Principal
from app.usage import TokenUsage, model_cost_usd

router = APIRouter()


def _required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("cannot be blank")
    return cleaned


class GoalRequest(WorkspaceCredentials):
    goal: str = Field(min_length=1, max_length=2000)
    _goal = field_validator("goal")(_required)


class CreateRunRequest(GoalRequest):
    # Send the same key again and you get the same run back, not a second one.
    request_key: str | None = Field(default=None, min_length=8, max_length=64)


class ListRunsRequest(WorkspaceCredentials):
    limit: int = Field(default=20, ge=1, le=50)


class RunRequest(WorkspaceCredentials):
    run_id: UUID


class ReviseRunRequest(GoalRequest):
    run_id: UUID


class ControlRequest(RunRequest):
    action: Literal["pause", "resume", "cancel"]


class TaskRequest(RunRequest):
    task_id: UUID


class DecideRequest(TaskRequest):
    approve: bool
    # Copied from the task, so the approval covers the action the person actually read.
    action_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=500)


class ReportRequest(TaskRequest):
    succeeded: bool
    summary: str = Field(min_length=1, max_length=2000)
    _summary = field_validator("summary")(_required)


class AddMemberRequest(WorkspaceCredentials):
    name: str = Field(min_length=1, max_length=80)
    role: Literal["operator", "approver", "viewer"]
    # Given an email address, this person signs in instead of being handed a key.
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    _name = field_validator("name")(_required)


class MemberRequest(WorkspaceCredentials):
    member_id: UUID


class TaskView(BaseModel):
    id: UUID
    step: str
    plan_version: int
    title: str
    role: str
    tool: str
    risk: str
    simulated: bool
    needs_approval: bool
    routing_reason: str
    arguments: dict[str, Any]
    depends_on: list[str]
    status: str
    action_hash: str
    result: dict[str, Any] | None = None
    error: str | None = None
    attempts: int


class AuditView(BaseModel):
    actor: str
    event: str
    step: str | None = None
    details: dict[str, Any]
    created_at: datetime


class Conflict(BaseModel):
    subject: str
    content: str
    data_class: str = "internal"


class RunView(BaseModel):
    id: UUID
    goal: str
    status: str
    planner: str
    plan_version: int
    notes: list[str]
    conflicts: list[Conflict]
    input_tokens: int
    output_tokens: int
    embedding_tokens: int
    estimated_model_cost_usd: float = 0.0
    planning_ms: int
    created_at: datetime
    updated_at: datetime
    tasks: list[TaskView]
    audit: list[AuditView]


class RunSummary(BaseModel):
    id: UUID
    goal: str
    status: str
    plan_version: int
    waiting_approvals: int
    created_at: datetime
    updated_at: datetime


class Handoff(BaseModel):
    run_id: UUID
    task_id: UUID
    title: str
    instructions: str


class MemberView(BaseModel):
    id: UUID
    name: str
    role: str
    created_at: datetime
    revoked_at: datetime | None = None
    expires_at: datetime | None = None
    signs_in: bool = False
    email: str | None = None


class NewMember(BaseModel):
    member_id: UUID
    # Shown once. Empty for someone who signs in.
    key: str | None = None


def _caller(request: Request, payload: WorkspaceCredentials) -> tuple[
    OrchestrationService, Principal
]:
    service: OrchestrationService = request.app.state.orchestration
    return service, service.principal(payload.workspace_id, payload.workspace_token)


def _view(run: dict[str, Any]) -> RunView:
    settings = get_settings()
    cost = model_cost_usd(
        TokenUsage(run["input_tokens"], run["output_tokens"], run["embedding_tokens"]),
        input_price=settings.price_input_per_million,
        output_price=settings.price_output_per_million,
        embedding_price=settings.price_embedding_per_million,
    )
    return RunView.model_validate({**run, "estimated_model_cost_usd": cost})


@router.get("/api/orchestrations/catalog")
def catalog(request: Request) -> dict[str, Any]:
    """Which role may use which tool, and which tools wait for a person."""
    service = request.app.state.orchestration
    jira = getattr(service.connectors, "jira", None)
    return describe_catalog(service.policy, JIRA_TOOLS if jira else frozenset())


@router.post("/api/orchestrations", response_model=RunView, status_code=201)
def create_run(payload: CreateRunRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.create(who, payload.goal, payload.request_key))


@router.post("/api/orchestrations/list", response_model=list[RunSummary])
def list_runs(payload: ListRunsRequest, request: Request) -> list[RunSummary]:
    service, who = _caller(request, payload)
    return [RunSummary.model_validate(row) for row in service.runs(who, payload.limit)]


@router.post("/api/orchestrations/get", response_model=RunView)
def get_run(payload: RunRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.get(who, payload.run_id))


@router.post("/api/orchestrations/advance", response_model=RunView)
def advance_run(payload: RunRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.advance(who, payload.run_id))


@router.post("/api/orchestrations/control", response_model=RunView)
def control_run(payload: ControlRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.control(who, payload.run_id, payload.action))


@router.post("/api/orchestrations/revise", response_model=RunView)
def revise_run(payload: ReviseRunRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.revise(who, payload.run_id, payload.goal))


@router.post("/api/orchestrations/decide", response_model=RunView)
def decide_task(payload: DecideRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(
        service.decide(
            who, payload.run_id, payload.task_id, approve=payload.approve,
            action_hash=payload.action_hash, reason=payload.reason,
        )
    )


@router.post("/api/orchestrations/retry", response_model=RunView)
def retry_task(payload: TaskRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(service.retry(who, payload.run_id, payload.task_id))


@router.post("/api/orchestrations/handoffs", response_model=list[Handoff])
def list_handoffs(payload: WorkspaceCredentials, request: Request) -> list[Handoff]:
    service, who = _caller(request, payload)
    return [Handoff.model_validate(row) for row in service.handoffs(who)]


@router.post("/api/orchestrations/report", response_model=RunView)
def report_handoff(payload: ReportRequest, request: Request) -> RunView:
    service, who = _caller(request, payload)
    return _view(
        service.report(
            who, payload.run_id, payload.task_id, succeeded=payload.succeeded,
            summary=payload.summary,
        )
    )


@router.post("/api/members", response_model=NewMember, status_code=201)
def add_member(payload: AddMemberRequest, request: Request) -> NewMember:
    service, who = _caller(request, payload)
    member_id, key = service.add_member(who, payload.name, payload.role, payload.email)
    return NewMember(member_id=member_id, key=key)


@router.post("/api/members/list", response_model=list[MemberView])
def list_members(payload: WorkspaceCredentials, request: Request) -> list[MemberView]:
    service, who = _caller(request, payload)
    return [MemberView.model_validate(row) for row in service.list_members(who)]


@router.post("/api/members/revoke", status_code=204)
def revoke_member(payload: MemberRequest, request: Request) -> None:
    service, who = _caller(request, payload)
    service.revoke_member(who, payload.member_id)
