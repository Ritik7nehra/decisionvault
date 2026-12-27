from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import SerializationFailure
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


class DatabaseNotConfigured(RuntimeError):
    pass


class WorkspaceAuthenticationError(PermissionError):
    pass


class ConversationNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class TurnContext:
    workspace_id: UUID
    conversation_id: UUID
    user_message_id: UUID
    history: list[dict[str, str]]


class Database:
    """CockroachDB repository with full-transaction retry semantics."""

    def __init__(
        self,
        database_url: str,
        embedding_dimension: int,
        pool_max_size: int = 4,
        transaction_retries: int = 4,
    ) -> None:
        self.database_url = database_url.strip()
        self.embedding_dimension = embedding_dimension
        self.pool_max_size = pool_max_size
        self.transaction_retries = transaction_retries
        self._pool: ConnectionPool | None = None

    def _get_pool(self) -> ConnectionPool:
        if not self.database_url:
            raise DatabaseNotConfigured(
                "DATABASE_URL is not configured. Copy .env.example to .env and add your "
                "CockroachDB Cloud connection string."
            )
        if self._pool is None:
            self._pool = ConnectionPool(
                conninfo=self.database_url,
                min_size=0,
                max_size=self.pool_max_size,
                kwargs={"row_factory": dict_row},
                open=True,
                timeout=15,
            )
        return self._pool

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _run_transaction[T](self, operation: Callable[[Connection[Any]], T]) -> T:
        last_error: Exception | None = None
        for attempt in range(self.transaction_retries):
            try:
                with self._get_pool().connection() as conn:
                    with conn.transaction():
                        return operation(conn)
            except SerializationFailure as exc:
                last_error = exc
                if attempt + 1 >= self.transaction_retries:
                    break
                time.sleep(min(0.05 * (2**attempt), 0.8))
        if last_error is not None:
            raise last_error
        raise RuntimeError("transaction retry loop ended unexpectedly")

    def _verify_workspace(self, conn: Connection[Any], workspace_id: UUID, token: str) -> None:
        row = conn.execute(
            """
            SELECT access_token_hash
            FROM workspaces
            WHERE id = %s
            """,
            (workspace_id,),
        ).fetchone()
        if row is None or not secrets.compare_digest(
            row["access_token_hash"], self._token_hash(token)
        ):
            raise WorkspaceAuthenticationError("Invalid workspace credentials")

    def _vector_literal(self, values: list[float]) -> str:
        if len(values) != self.embedding_dimension:
            raise ValueError(
                f"Embedding has {len(values)} dimensions; expected {self.embedding_dimension}."
            )
        return "[" + ",".join(f"{float(value):.9g}" for value in values) + "]"

    def create_workspace(self, name: str) -> dict[str, Any]:
        workspace_id = uuid4()
        token = secrets.token_urlsafe(32)
        token_hash = self._token_hash(token)

        def operation(conn: Connection[Any]) -> dict[str, Any]:
            row = conn.execute(
                """
                INSERT INTO workspaces (id, name, access_token_hash)
                VALUES (%s, %s, %s)
                RETURNING id, name, created_at
                """,
                (workspace_id, name, token_hash),
            ).fetchone()
            assert row is not None
            return {**row, "workspace_token": token}

        return self._run_transaction(operation)

    def create_conversation(
        self, workspace_id: UUID, token: str, label: str | None = None
    ) -> dict[str, Any]:
        conversation_id = uuid4()

        def operation(conn: Connection[Any]) -> dict[str, Any]:
            self._verify_workspace(conn, workspace_id, token)
            row = conn.execute(
                """
                INSERT INTO conversations (id, workspace_id, label)
                VALUES (%s, %s, %s)
                RETURNING id, created_at
                """,
                (conversation_id, workspace_id, label),
            ).fetchone()
            assert row is not None
            return {"conversation_id": row["id"], "created_at": row["created_at"]}

        return self._run_transaction(operation)

    def prepare_turn(
        self,
        workspace_id: UUID,
        token: str,
        conversation_id: UUID | None,
        message: str,
        history_limit: int,
    ) -> TurnContext:
        user_message_id = uuid4()

        def operation(conn: Connection[Any]) -> TurnContext:
            self._verify_workspace(conn, workspace_id, token)
            resolved_conversation_id = conversation_id
            if resolved_conversation_id is None:
                resolved_conversation_id = uuid4()
                conn.execute(
                    """
                    INSERT INTO conversations (id, workspace_id, label)
                    VALUES (%s, %s, %s)
                    """,
                    (resolved_conversation_id, workspace_id, "Fresh session"),
                )
            else:
                existing = conn.execute(
                    """
                    SELECT id
                    FROM conversations
                    WHERE id = %s AND workspace_id = %s
                    """,
                    (resolved_conversation_id, workspace_id),
                ).fetchone()
                if existing is None:
                    raise ConversationNotFoundError("Conversation not found in this workspace")

            conn.execute(
                """
                INSERT INTO messages (id, conversation_id, role, content)
                VALUES (%s, %s, 'user', %s)
                """,
                (user_message_id, resolved_conversation_id, message),
            )
            history_rows = conn.execute(
                """
                SELECT role, content
                FROM (
                    SELECT role, content, created_at
                    FROM messages
                    WHERE conversation_id = %s AND id <> %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                ) recent
                ORDER BY created_at ASC
                """,
                (resolved_conversation_id, user_message_id, history_limit),
            ).fetchall()
            history = [
                {"role": str(row["role"]), "content": str(row["content"])}
                for row in history_rows
            ]
            return TurnContext(
                workspace_id=workspace_id,
                conversation_id=resolved_conversation_id,
                user_message_id=user_message_id,
                history=history,
            )

        return self._run_transaction(operation)

    def search_memories(
        self,
        workspace_id: UUID,
        token: str,
        embedding: list[float],
        limit: int,
    ) -> list[dict[str, Any]]:
        vector = self._vector_literal(embedding)
        dimension = self.embedding_dimension
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)
            rows = conn.execute(
                f"""
                SELECT
                    id,
                    memory_type,
                    subject,
                    content,
                    stance,
                    status,
                    importance,
                    confidence,
                    created_at,
                    updated_at,
                    superseded_by_id,
                    1 - (embedding <=> %s::VECTOR({dimension})) AS similarity
                FROM memories
                WHERE workspace_id = %s AND status = 'active'
                ORDER BY embedding <=> %s::VECTOR({dimension})
                LIMIT %s
                """,
                (vector, workspace_id, vector, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_memories(
        self, workspace_id: UUID, token: str, limit: int
    ) -> list[dict[str, Any]]:
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)
            rows = conn.execute(
                """
                SELECT
                    id,
                    memory_type,
                    subject,
                    content,
                    stance,
                    status,
                    importance,
                    confidence,
                    created_at,
                    updated_at,
                    superseded_by_id
                FROM memories
                WHERE workspace_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                (workspace_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def commit_turn(
        self,
        *,
        turn: TurnContext,
        token: str,
        answer: str,
        plan: dict[str, Any],
        memory_embedding: list[float] | None,
        retrieved_memory_ids: list[UUID],
        model_id: str,
        embedding_model_id: str,
        latency_ms: int,
    ) -> dict[str, Any]:
        assistant_message_id = uuid4()
        agent_run_id = uuid4()
        memory_action = plan["memory_action"]
        should_store = bool(memory_action.get("store"))
        new_memory_id = uuid4() if should_store else None
        supersede_ids = [
            UUID(str(value)) for value in memory_action.get("supersedes_memory_ids", [])
        ]

        if should_store and memory_embedding is None:
            raise ValueError("memory_embedding is required when storing a memory")
        vector = self._vector_literal(memory_embedding or []) if should_store else None

        def operation(conn: Connection[Any]) -> dict[str, Any]:
            self._verify_workspace(conn, turn.workspace_id, token)
            conversation = conn.execute(
                """
                SELECT id
                FROM conversations
                WHERE id = %s AND workspace_id = %s
                """,
                (turn.conversation_id, turn.workspace_id),
            ).fetchone()
            if conversation is None:
                raise ConversationNotFoundError("Conversation not found in this workspace")

            conn.execute(
                """
                INSERT INTO messages (id, conversation_id, role, content, metadata)
                VALUES (%s, %s, 'assistant', %s, %s)
                """,
                (
                    assistant_message_id,
                    turn.conversation_id,
                    answer,
                    Jsonb({"agent_run_id": str(agent_run_id)}),
                ),
            )

            if should_store and new_memory_id is not None and vector is not None:
                conn.execute(
                    f"""
                    INSERT INTO memories (
                        id,
                        workspace_id,
                        source_message_id,
                        memory_type,
                        subject,
                        content,
                        stance,
                        importance,
                        confidence,
                        embedding,
                        metadata
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::VECTOR({self.embedding_dimension}), %s
                    )
                    """,
                    (
                        new_memory_id,
                        turn.workspace_id,
                        turn.user_message_id,
                        memory_action["memory_type"],
                        memory_action["subject"],
                        memory_action["content"],
                        memory_action["stance"],
                        memory_action["importance"],
                        memory_action["confidence"],
                        vector,
                        Jsonb(
                            {
                                "rationale": memory_action.get("rationale", ""),
                                "conflict_memory_ids": memory_action.get(
                                    "conflict_memory_ids", []
                                ),
                            }
                        ),
                    ),
                )

                valid_supersede_ids = [
                    memory_id for memory_id in supersede_ids if memory_id in retrieved_memory_ids
                ]
                updated_supersede_ids: list[UUID] = []
                if valid_supersede_ids:
                    updated_rows = conn.execute(
                        """
                        UPDATE memories
                        SET status = 'superseded',
                            superseded_by_id = %s,
                            updated_at = now()
                        WHERE workspace_id = %s
                          AND id = ANY(%s::UUID[])
                          AND status = 'active'
                        RETURNING id
                        """,
                        (new_memory_id, turn.workspace_id, valid_supersede_ids),
                    ).fetchall()
                    updated_supersede_ids = [row["id"] for row in updated_rows]
                supersede_ids[:] = updated_supersede_ids

            conn.execute(
                """
                INSERT INTO agent_runs (
                    id,
                    conversation_id,
                    input_message_id,
                    output_message_id,
                    retrieved_memory_ids,
                    plan,
                    model_id,
                    embedding_model_id,
                    latency_ms,
                    status
                )
                VALUES (%s, %s, %s, %s, %s::UUID[], %s, %s, %s, %s, 'completed')
                """,
                (
                    agent_run_id,
                    turn.conversation_id,
                    turn.user_message_id,
                    assistant_message_id,
                    retrieved_memory_ids,
                    Jsonb(plan),
                    model_id,
                    embedding_model_id,
                    latency_ms,
                ),
            )

            return {
                "assistant_message_id": assistant_message_id,
                "agent_run_id": agent_run_id,
                "new_memory_id": new_memory_id,
                "superseded_memory_ids": list(supersede_ids),
            }

        return self._run_transaction(operation)

    def record_failed_run(
        self,
        *,
        turn: TurnContext,
        token: str,
        model_id: str,
        embedding_model_id: str,
        latency_ms: int,
        error_code: str,
    ) -> UUID:
        run_id = uuid4()

        def operation(conn: Connection[Any]) -> UUID:
            self._verify_workspace(conn, turn.workspace_id, token)
            conn.execute(
                """
                INSERT INTO agent_runs (
                    id,
                    conversation_id,
                    input_message_id,
                    retrieved_memory_ids,
                    plan,
                    model_id,
                    embedding_model_id,
                    latency_ms,
                    status,
                    error_code
                )
                VALUES (%s, %s, %s, ARRAY[]::UUID[], '{}'::JSONB, %s, %s, %s, 'failed', %s)
                """,
                (
                    run_id,
                    turn.conversation_id,
                    turn.user_message_id,
                    model_id,
                    embedding_model_id,
                    latency_ms,
                    error_code[:120],
                ),
            )
            return run_id

        return self._run_transaction(operation)

    def ping(self) -> dict[str, Any]:
        with self._get_pool().connection() as conn:
            row = conn.execute(
                "SELECT current_database() AS database_name, version() AS version"
            ).fetchone()
        assert row is not None
        return dict(row)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
