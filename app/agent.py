from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.ai import AIService
from app.models import AgentPlan, ChatResponse, MemoryWriteView, RetrievedMemory
from app.usage import TokenUsage, track_usage

if TYPE_CHECKING:
    from app.db import Database

logger = logging.getLogger("decisionvault")


@contextmanager
def timed(timings: dict[str, int], key: str) -> Iterator[None]:
    """Add the time spent in the block, even when it raises."""
    started = time.perf_counter()
    try:
        yield
    finally:
        timings[key] += int((time.perf_counter() - started) * 1000)


class DecisionAgent:
    def __init__(
        self,
        *,
        database: Database,
        ai_service: AIService,
        history_limit: int,
        memory_top_k: int,
    ) -> None:
        self.database = database
        self.ai_service = ai_service
        self.history_limit = history_limit
        self.memory_top_k = memory_top_k

    def chat(
        self,
        *,
        workspace_id: UUID,
        workspace_token: str,
        conversation_id: UUID | None,
        message: str,
        record_memory: bool = True,
    ) -> ChatResponse:
        with track_usage() as usage:
            return self._chat(
                usage,
                workspace_id=workspace_id,
                workspace_token=workspace_token,
                conversation_id=conversation_id,
                message=message,
                record_memory=record_memory,
            )

    def _chat(
        self,
        usage: TokenUsage,
        *,
        workspace_id: UUID,
        workspace_token: str,
        conversation_id: UUID | None,
        message: str,
        record_memory: bool,
    ) -> ChatResponse:
        started = time.perf_counter()
        timings = {"embed_ms": 0, "search_ms": 0, "plan_ms": 0}
        turn = self.database.prepare_turn(
            workspace_id=workspace_id,
            token=workspace_token,
            conversation_id=conversation_id,
            message=message,
            history_limit=self.history_limit,
        )

        try:
            with timed(timings, "embed_ms"):
                query_embedding = self.ai_service.embed(message)
            with timed(timings, "search_ms"):
                raw_memories = self.database.search_memories(
                    workspace_id=workspace_id,
                    token=workspace_token,
                    embedding=query_embedding,
                    limit=self.memory_top_k,
                    text=message,
                )
            memories = []
            for index, memory in enumerate(raw_memories, start=1):
                enriched = dict(memory)
                enriched["label"] = f"M{index}"
                memories.append(enriched)

            with timed(timings, "plan_ms"):
                raw_plan = self.ai_service.plan(
                    message=message,
                    history=turn.history,
                    memories=memories,
                )
            plan = self._normalize_plan(raw_plan, memories, message)
            if not record_memory:
                plan.memory_action.store = False
                plan.memory_action.supersedes_memory_ids = []
            memory_embedding = None
            if plan.memory_action.store:
                with timed(timings, "embed_ms"):
                    memory_embedding = self.ai_service.embed(plan.memory_action.content)

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            plan_dict = plan.model_dump(mode="json")
            retrieved_ids = [UUID(str(memory["id"])) for memory in memories]
            commit = self.database.commit_turn(
                turn=turn,
                token=workspace_token,
                answer=plan.assistant_response,
                plan=plan_dict,
                memory_embedding=memory_embedding,
                retrieved_memory_ids=retrieved_ids,
                model_id=self.ai_service.model_id,
                embedding_model_id=self.ai_service.embedding_model_id,
                latency_ms=elapsed_ms,
                metrics={**timings, **asdict(usage)},
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            with suppress(Exception):
                self.database.record_failed_run(
                    turn=turn,
                    token=workspace_token,
                    model_id=self.ai_service.model_id,
                    embedding_model_id=self.ai_service.embedding_model_id,
                    latency_ms=elapsed_ms,
                    error_code=exc.__class__.__name__,
                    metrics={**timings, **asdict(usage)},
                )
            self._log_turn("failed", elapsed_ms, timings, usage)
            raise

        self._log_turn("completed", elapsed_ms, timings, usage)

        retrieved_views = [
            RetrievedMemory(
                id=memory["id"],
                memory_type=memory["memory_type"],
                subject=memory["subject"],
                content=memory["content"],
                stance=memory["stance"],
                status=memory["status"],
                importance=memory["importance"],
                confidence=float(memory["confidence"]),
                created_at=memory["created_at"],
                updated_at=memory["updated_at"],
                superseded_by_id=memory["superseded_by_id"],
                data_class=memory.get("data_class", "internal"),
                label=memory["label"],
                similarity=float(memory["similarity"]),
                matched_by=memory.get("matched_by", []),
            )
            for memory in memories
        ]

        memory_write = None
        if plan.memory_action.store and commit["new_memory_id"] is not None:
            memory_write = MemoryWriteView(
                id=commit["new_memory_id"],
                memory_type=plan.memory_action.memory_type,
                subject=plan.memory_action.subject,
                content=plan.memory_action.content,
                stance=plan.memory_action.stance,
                importance=plan.memory_action.importance,
                status="proposed" if commit["pending_replacement_ids"] else "active",
                replaces_memory_ids=commit["pending_replacement_ids"],
            )

        found = "1 active memory" if len(memories) == 1 else f"{len(memories)} active memories"
        actions = [f"Retrieved {found} by meaning and by words with CockroachDB."]
        if plan.memory_action.conflict_memory_ids:
            labels = [
                str(memory["label"])
                for memory in memories
                if str(memory["id"]) in plan.memory_action.conflict_memory_ids
            ]
            actions.append("Detected a conflict with " + ", ".join(labels) + ".")
        if not record_memory:
            actions.append("Checked only. No memory was written.")
        elif memory_write is None and plan.memory_action.conflict_memory_ids:
            actions.append(
                "Nothing was saved. To change that decision, say that you are replacing it."
            )
        elif memory_write is None:
            actions.append("No durable memory write was needed for this turn.")
        elif memory_write.status == "proposed":
            actions.append(
                f"Proposed a change to {len(memory_write.replaces_memory_ids)} earlier "
                "record(s). Nothing is replaced until you approve it."
            )
        else:
            actions.append(
                f"Stored a durable {memory_write.memory_type} memory in CockroachDB."
            )

        return ChatResponse(
            conversation_id=turn.conversation_id,
            user_message_id=turn.user_message_id,
            assistant_message_id=commit["assistant_message_id"],
            answer=plan.assistant_response,
            conflict_detected=bool(plan.memory_action.conflict_memory_ids),
            conflicting_memory_ids=plan.memory_action.conflict_memory_ids,
            retrieved_memories=retrieved_views,
            memory_write=memory_write,
            actions=actions,
            agent_run_id=commit["agent_run_id"],
            model_id=self.ai_service.model_id,
            latency_ms=elapsed_ms,
        )

    def _log_turn(
        self, status: str, latency_ms: int, timings: dict[str, int], usage: TokenUsage
    ) -> None:
        # One JSON line per turn for log queries. It holds no message text or credentials.
        logger.info(
            json.dumps(
                {
                    "event": "chat_turn",
                    "status": status,
                    "model_id": self.ai_service.model_id,
                    "latency_ms": latency_ms,
                    **timings,
                    **asdict(usage),
                }
            )
        )

    @staticmethod
    def _normalize_plan(
        plan: AgentPlan, memories: list[dict[str, Any]], current_message: str
    ) -> AgentPlan:
        label_to_id: dict[str, str] = {}
        valid_ids: set[str] = set()
        for memory in memories:
            memory_id = str(memory["id"])
            valid_ids.add(memory_id)
            label_to_id[str(memory["label"]).upper()] = memory_id

        def resolve(values: list[str]) -> list[str]:
            resolved: list[str] = []
            for value in values:
                candidate = str(value).strip()
                mapped = label_to_id.get(candidate.upper(), candidate)
                if mapped in valid_ids and mapped not in resolved:
                    resolved.append(mapped)
            return resolved

        action = plan.memory_action.model_copy(deep=True)
        action.conflict_memory_ids = resolve(action.conflict_memory_ids)
        action.supersedes_memory_ids = [
            memory_id
            for memory_id in resolve(action.supersedes_memory_ids)
            if memory_id in action.conflict_memory_ids
        ]
        # A contradiction the user has not committed to (a question, an idea, or an
        # unsure model) is reported to them but never written down.
        uncommitted = bool(action.conflict_memory_ids) and not action.supersedes_memory_ids

        if not action.store or action.memory_type == "none" or uncommitted:
            action.store = False
            action.memory_type = "none"
            action.subject = ""
            action.content = ""
            action.stance = "neutral"
            action.supersedes_memory_ids = []
        else:
            action.subject = " ".join(action.subject.strip().split()) or "general project decision"
            action.content = action.content.strip() or current_message.strip()
            if len(action.content) > 2400:
                action.content = action.content[:2400]

        response = (
            plan.assistant_response.strip()
            or "I processed the request using durable memory."
        )
        return AgentPlan(assistant_response=response, memory_action=action)
