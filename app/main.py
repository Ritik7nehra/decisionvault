from __future__ import annotations

import logging
import time
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from mangum import Mangum

from app.agent import DecisionAgent
from app.ai import AIServiceError, BedrockAIService, DeterministicAIService
from app.config import get_settings
from app.db import (
    ConversationNotFoundError,
    Database,
    DatabaseNotConfigured,
    MemoryConflictError,
    MemoryNotFoundError,
    RateLimitError,
    WorkspaceAuthenticationError,
)
from app.mcp_inspector import CockroachMCPInspector
from app.models import (
    ChatRequest,
    ChatResponse,
    CreateWorkspaceRequest,
    CreateWorkspaceResponse,
    FoundMemory,
    HealthResponse,
    ListMemoriesRequest,
    MCPInspectResponse,
    MemoryView,
    NewConversationRequest,
    NewConversationResponse,
    PublicConfigResponse,
    ResolveMemoryRequest,
    ResolveMemoryResponse,
    SearchMemoriesRequest,
    UsageRequest,
    UsageResponse,
)
from app.usage import TokenUsage, model_cost_usd

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("decisionvault")
# Lambda installs its own log handler first, which makes basicConfig do nothing there.
logger.setLevel(getattr(logging, settings.log_level, logging.INFO))

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="An agentic project-decision memory system powered by CockroachDB and AWS.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Request-ID"],
)

database = Database(
    database_url=settings.database_url,
    embedding_dimension=settings.embedding_dimension,
    pool_max_size=settings.db_pool_max_size,
    transaction_retries=settings.db_transaction_retries,
    chat_limit_per_workspace_hourly=settings.chat_limit_per_workspace_hourly,
    chat_limit_daily=settings.chat_limit_daily,
)
if settings.ai_mode == "deterministic":
    ai_service = DeterministicAIService(settings.embedding_dimension)
else:
    ai_service = BedrockAIService(
        region=settings.aws_region,
        model_id=settings.bedrock_chat_model_id,
        embedding_model_id=settings.bedrock_embedding_model_id,
        embedding_dimension=settings.embedding_dimension,
    )
agent = DecisionAgent(
    database=database,
    ai_service=ai_service,
    history_limit=settings.conversation_history_limit,
    memory_top_k=settings.memory_top_k,
)
mcp_inspector = CockroachMCPInspector(
    url=settings.cockroach_mcp_url,
    api_key=settings.cockroach_mcp_api_key,
    cluster_id=settings.cockroach_cluster_id,
    database=settings.cockroach_database,
    enabled=settings.mcp_inspector_enabled,
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid4()))
    started = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "request_id=%s method=%s path=%s latency_ms=%s",
            request_id,
            request.method,
            request.url.path,
            elapsed_ms,
        )
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/assets/") and response.status_code in (200, 304):
        # The build puts a fingerprint of the content in these names, so they never change.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not request.url.path.startswith("/api/"):
        # Other page files keep their names between releases, so the browser must ask again.
        response.headers["Cache-Control"] = "no-cache"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(WorkspaceAuthenticationError)
async def workspace_auth_error(_: Request, exc: WorkspaceAuthenticationError):
    return JSONResponse(status_code=403, content={"detail": str(exc), "code": "workspace_auth"})


@app.exception_handler(ConversationNotFoundError)
async def conversation_not_found(_: Request, exc: ConversationNotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc), "code": "conversation"})


@app.exception_handler(DatabaseNotConfigured)
async def database_config_error(_: Request, exc: DatabaseNotConfigured):
    return JSONResponse(status_code=503, content={"detail": str(exc), "code": "database_config"})


@app.exception_handler(MemoryConflictError)
async def memory_conflict(_: Request, exc: MemoryConflictError):
    return JSONResponse(status_code=409, content={"detail": str(exc), "code": "memory_conflict"})


@app.exception_handler(MemoryNotFoundError)
async def memory_not_found(_: Request, exc: MemoryNotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc), "code": "memory"})


@app.exception_handler(RateLimitError)
async def rate_limited(_: Request, exc: RateLimitError):
    return JSONResponse(status_code=429, content={"detail": str(exc), "code": "rate_limit"})


@app.exception_handler(AIServiceError)
async def ai_service_error(_: Request, exc: AIServiceError):
    # Provider errors can name the AWS account and role, so they stay in the server log.
    logger.error("AI service request failed", exc_info=exc)
    return JSONResponse(
        status_code=502,
        content={
            "detail": "The AI service could not complete this request. Try again shortly.",
            "code": "ai_service",
        },
    )


@app.get("/api/config", response_model=PublicConfigResponse)
def public_config() -> PublicConfigResponse:
    return PublicConfigResponse(
        app_name=settings.app_name,
        app_env=settings.app_env,
        ai_mode=settings.ai_mode,
        aws_region=settings.aws_region,
        bedrock_chat_model_id=ai_service.model_id,
        bedrock_embedding_model_id=ai_service.embedding_model_id,
        embedding_dimension=settings.embedding_dimension,
        database_configured=settings.database_configured,
        mcp_configured=mcp_inspector.configured,
        mcp_inspector_enabled=settings.mcp_inspector_enabled,
    )


@app.get("/api/health", response_model=HealthResponse)
def health(deep: bool = False) -> HealthResponse:
    database_details = None
    status = "ok"
    if deep and settings.database_configured:
        try:
            database_details = database.ping()
        except Exception as exc:
            status = "degraded"
            database_details = {"error": exc.__class__.__name__}
    elif not settings.database_configured:
        status = "configuration_required"
    return HealthResponse(
        status=status,
        database_configured=settings.database_configured,
        ai_mode=settings.ai_mode,
        mcp_configured=mcp_inspector.configured,
        database=database_details,
    )


@app.post("/api/workspaces", response_model=CreateWorkspaceResponse, status_code=201)
def create_workspace(payload: CreateWorkspaceRequest) -> CreateWorkspaceResponse:
    result = database.create_workspace(payload.name)
    return CreateWorkspaceResponse(
        workspace_id=result["id"],
        workspace_token=result["workspace_token"],
        name=result["name"],
        created_at=result["created_at"],
    )


@app.post("/api/conversations", response_model=NewConversationResponse, status_code=201)
def create_conversation(payload: NewConversationRequest) -> NewConversationResponse:
    result = database.create_conversation(
        workspace_id=payload.workspace_id,
        token=payload.workspace_token,
        label=payload.label,
    )
    return NewConversationResponse(**result)


@app.post("/api/chat", response_model=ChatResponse)
def chat(payload: ChatRequest) -> ChatResponse:
    if len(payload.message) > settings.request_max_chars:
        raise HTTPException(status_code=413, detail="Message is too long")
    return agent.chat(
        workspace_id=payload.workspace_id,
        workspace_token=payload.workspace_token,
        conversation_id=payload.conversation_id,
        message=payload.message,
        record_memory=payload.record_memory,
    )


@app.post("/api/memories/list", response_model=list[MemoryView])
def list_memories(payload: ListMemoriesRequest) -> list[MemoryView]:
    rows = database.list_memories(
        workspace_id=payload.workspace_id,
        token=payload.workspace_token,
        limit=payload.limit,
    )
    return [MemoryView(**row) for row in rows]


@app.post("/api/memories/search", response_model=list[FoundMemory])
def search_memories(payload: SearchMemoriesRequest) -> list[FoundMemory]:
    """Find decisions, old ones included, by meaning and by words."""
    database.verify_workspace(payload.workspace_id, payload.workspace_token)
    rows = database.search_memories(
        workspace_id=payload.workspace_id,
        token=payload.workspace_token,
        embedding=ai_service.embed(payload.query),
        limit=payload.limit,
        text=payload.query,
        include_history=True,
    )
    return [FoundMemory(**row) for row in rows]


@app.post("/api/memories/resolve", response_model=ResolveMemoryResponse)
def resolve_memory(payload: ResolveMemoryRequest) -> ResolveMemoryResponse:
    result = database.resolve_proposal(
        workspace_id=payload.workspace_id,
        token=payload.workspace_token,
        memory_id=payload.memory_id,
        approve=payload.approve,
    )
    return ResolveMemoryResponse(**result)


@app.post("/api/usage", response_model=UsageResponse)
def usage(payload: UsageRequest) -> UsageResponse:
    summary = database.usage_summary(
        workspace_id=payload.workspace_id,
        token=payload.workspace_token,
        hours=payload.hours,
    )
    cost = model_cost_usd(
        TokenUsage(
            input_tokens=summary["input_tokens"],
            output_tokens=summary["output_tokens"],
            embedding_tokens=summary["embedding_tokens"],
        ),
        input_price=settings.price_input_per_million,
        output_price=settings.price_output_per_million,
        embedding_price=settings.price_embedding_per_million,
    )
    return UsageResponse(hours=payload.hours, estimated_model_cost_usd=cost, **summary)


@app.get("/api/mcp/inspect", response_model=MCPInspectResponse)
async def inspect_mcp() -> MCPInspectResponse:
    return await mcp_inspector.inspect()


# The page is built from web/ into app/static. The API still works without it.
STATIC_DIR = Path(__file__).resolve().parent / "static"
if (STATIC_DIR / "index.html").is_file():
    # Only page files are compressed; neither Lambda nor API Gateway would do it for us.
    page = GZipMiddleware(StaticFiles(directory=STATIC_DIR, html=True), minimum_size=1000)
    app.mount("/", page, name="static")
else:
    logger.warning("The web page is not built: npm --prefix web ci && npm --prefix web run build")

_http_handler = Mangum(app, lifespan="off")


def handler(event, context):
    """Lambda entry point: web requests, plus a database setup task for the owner."""
    # Only a direct, IAM-authorised invoke can send this key. API Gateway builds the event
    # for a web request itself, so a visitor cannot add it.
    if event.get("decisionvault_task") == "migrate":
        from scripts.migrate import main as migrate

        return {"exit_code": migrate()}
    return _http_handler(event, context)
