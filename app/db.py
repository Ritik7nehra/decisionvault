from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import SerializationFailure
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.audit import record_event
from app.classes import AGENT_MAXIMUM, allowed, highest
from app.search import CANDIDATES, any_word_query, is_lookup, merge, plain_words

METRIC_COLUMNS = (
    "embed_ms",
    "search_ms",
    "plan_ms",
    "input_tokens",
    "output_tokens",
    "embedding_tokens",
)


def metric_values(metrics: dict[str, int] | None) -> list[int | None]:
    return [(metrics or {}).get(column) for column in METRIC_COLUMNS]


class DatabaseNotConfigured(RuntimeError):
    pass


class WorkspaceAuthenticationError(PermissionError):
    pass


class ConversationNotFoundError(LookupError):
    pass


class MemoryConflictError(RuntimeError):
    """The memory being resolved or replaced has changed since it was read."""


class MemoryNotFoundError(LookupError):
    pass


class RateLimitError(RuntimeError):
    pass


class ApproverRequired(PermissionError):
    """The workspace has an approver, so this change needs that key."""


def find_member(
    conn: Connection[Any], workspace_id: UUID, digest: str
) -> dict[str, Any] | None:
    """The member behind a key or a sign-in session that is neither revoked nor expired."""
    return conn.execute(
        """
        SELECT id, name, role, FALSE AS signed_in
        FROM workspace_members
        WHERE workspace_id = %s AND key_hash = %s
          AND revoked_at IS NULL AND expires_at > now()
        UNION ALL
        SELECT m.id, m.name, m.role, TRUE AS signed_in
        FROM member_sessions AS s
        JOIN workspace_members AS m ON m.id = s.member_id
        WHERE s.workspace_id = %s AND s.key_hash = %s
          AND s.expires_at > now() AND m.revoked_at IS NULL
        """,
        (workspace_id, digest, workspace_id, digest),
    ).fetchone()


def has_approver(conn: Connection[Any], workspace_id: UUID) -> bool:
    """An expired key still counts: letting it lapse must not hand approval to the owner."""
    return conn.execute(
        """
        SELECT 1 FROM workspace_members
        WHERE workspace_id = %s AND role = 'approver' AND revoked_at IS NULL
        LIMIT 1
        """,
        (workspace_id,),
    ).fetchone() is not None


def member_actor(role: str, name: str, signed_in: bool) -> str:
    """How a member is named in the audit trail."""
    return f"{role}:{name}" + (" (signed in)" if signed_in else "")


@dataclass(frozen=True)
class TurnContext:
    workspace_id: UUID
    conversation_id: UUID
    user_message_id: UUID
    history: list[dict[str, str]]


def _found_columns(dimension: int) -> str:
    return f"""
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
            data_class,
            1 - (embedding <=> %s::VECTOR({dimension})) AS similarity
    """


def memory_search_sql(dimension: int, include_history: bool = False) -> str:
    """Workspace-scoped cosine search, over active memories unless history is asked for."""
    only_active = "" if include_history else "AND status = 'active'"
    return f"""
        SELECT {_found_columns(dimension)}
        FROM memories
        WHERE workspace_id = %s {only_active}
        ORDER BY embedding <=> %s::VECTOR({dimension})
        LIMIT %s
    """


def word_search_sql(dimension: int, include_history: bool = False) -> str:
    """Workspace-scoped full-text search, best word match first."""
    only_active = "" if include_history else "AND status = 'active'"
    return f"""
        SELECT {_found_columns(dimension)}
        FROM memories
        WHERE workspace_id = %s {only_active} AND search_terms @@ %s::TSQUERY
        ORDER BY ts_rank(search_terms, %s::TSQUERY) DESC, created_at DESC, id
        LIMIT %s
    """


class Database:
    """CockroachDB repository with full-transaction retry semantics."""

    def __init__(
        self,
        database_url: str,
        embedding_dimension: int,
        pool_max_size: int = 4,
        transaction_retries: int = 4,
        chat_limit_per_workspace_hourly: int = 30,
        chat_limit_daily: int = 500,
    ) -> None:
        self.database_url = database_url.strip()
        self.embedding_dimension = embedding_dimension
        self.pool_max_size = pool_max_size
        self.transaction_retries = transaction_retries
        self.chat_limit_per_workspace_hourly = chat_limit_per_workspace_hourly
        self.chat_limit_daily = chat_limit_daily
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
                with self._get_pool().connection() as conn, conn.transaction():
                    return operation(conn)
            except SerializationFailure as exc:
                last_error = exc
                if attempt + 1 >= self.transaction_retries:
                    break
                time.sleep(min(0.05 * (2**attempt), 0.8))
        if last_error is not None:
            raise last_error
        raise RuntimeError("transaction retry loop ended unexpectedly")

    def run_transaction[T](self, operation: Callable[[Connection[Any]], T]) -> T:
        return self._run_transaction(operation)

    def connection(self) -> AbstractContextManager[Connection[Any]]:
        return self._get_pool().connection()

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

    def verify_workspace(self, workspace_id: UUID, token: str) -> None:
        """Refuse wrong credentials before the caller spends anything on their behalf."""
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)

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

    def _enforce_chat_limits(self, workspace_id: UUID, token: str) -> None:
        """Reject a turn before any model call once a usage cap is reached.

        This runs outside the write transaction so that concurrent turns do not all
        contend on the same rows. Simultaneous requests can therefore overshoot a cap
        by at most the number in flight.
        """
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)
            row = conn.execute(
                """
                SELECT
                    count(*) AS daily,
                    count(*) FILTER (
                        WHERE c.workspace_id = %s
                          AND m.created_at > now() - INTERVAL '1 hour'
                    ) AS workspace_hourly
                FROM messages AS m
                JOIN conversations AS c ON c.id = m.conversation_id
                WHERE m.role = 'user' AND m.created_at > now() - INTERVAL '24 hours'
                """,
                (workspace_id,),
            ).fetchone()
        assert row is not None
        if row["workspace_hourly"] >= self.chat_limit_per_workspace_hourly:
            raise RateLimitError("This workspace reached its hourly message limit.")
        if row["daily"] >= self.chat_limit_daily:
            raise RateLimitError("This demo reached its daily message limit.")

    def prepare_turn(
        self,
        workspace_id: UUID,
        token: str,
        conversation_id: UUID | None,
        message: str,
        history_limit: int,
    ) -> TurnContext:
        self._enforce_chat_limits(workspace_id, token)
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

    def search_candidates(
        self,
        workspace_id: UUID,
        token: str,
        embedding: list[float],
        text: str,
        include_history: bool = False,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The two ranked lists before merging: closest in meaning, then matching words."""
        vector = self._vector_literal(embedding)
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)
            return self._candidates(conn, workspace_id, vector, text, include_history)

    def _candidates(
        self,
        conn: Connection[Any],
        workspace_id: UUID,
        vector: str,
        text: str,
        include_history: bool,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        dimension = self.embedding_dimension
        by_meaning = conn.execute(
            memory_search_sql(dimension, include_history),
            (vector, workspace_id, vector, CANDIDATES),
        ).fetchall()
        query = ""
        if words := plain_words(text):
            stems = conn.execute(
                "SELECT to_tsvector('english', %s)::STRING AS stems", (words,)
            ).fetchone()
            query = any_word_query(stems["stems"])
        by_words = []
        if query:
            by_words = conn.execute(
                word_search_sql(dimension, include_history),
                (vector, workspace_id, query, query, CANDIDATES),
            ).fetchall()
        return [dict(row) for row in by_meaning], [dict(row) for row in by_words]

    def related_memories(
        self,
        workspace_id: UUID,
        embedding: list[float],
        limit: int,
        *,
        text: str = "",
        clearance: str = AGENT_MAXIMUM,
    ) -> list[dict[str, Any]]:
        """Active memories for a caller the service has ALREADY authorised. No token check.

        Nothing above the clearance is returned.
        """
        vector = self._vector_literal(embedding)
        with self._get_pool().connection() as conn:
            found = self._candidates(
                conn, workspace_id, vector, text if is_lookup(text) else "", False
            )
        by_meaning, by_words = (
            [row for row in ranked if allowed(row["data_class"], clearance)] for ranked in found
        )
        return merge(by_meaning, by_words, limit)

    def search_memories(
        self,
        workspace_id: UUID,
        token: str,
        embedding: list[float],
        limit: int,
        *,
        text: str = "",
        include_history: bool = False,
    ) -> list[dict[str, Any]]:
        by_meaning, by_words = self.search_candidates(
            workspace_id, token, embedding, text if is_lookup(text) else "", include_history
        )
        return merge(by_meaning, by_words, limit)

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
                    superseded_by_id,
                    data_class,
                    metadata->'replaces' AS replaces_memory_ids
                FROM memories
                WHERE workspace_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                (workspace_id, limit),
            ).fetchall()
        return [
            {**row, "replaces_memory_ids": row["replaces_memory_ids"] or []} for row in rows
        ]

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
        metrics: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        assistant_message_id = uuid4()
        agent_run_id = uuid4()
        memory_action = plan["memory_action"]
        should_store = bool(memory_action.get("store"))
        new_memory_id = uuid4() if should_store else None
        # Anything that contradicts an active decision waits for a person to approve it,
        # whether or not the model judged that the user had committed to the change.
        affected = memory_action.get("supersedes_memory_ids") or memory_action.get(
            "conflict_memory_ids", []
        )
        pending_ids = [
            memory_id
            for memory_id in (UUID(str(value)) for value in affected)
            if should_store and memory_id in retrieved_memory_ids
        ]
        new_status = "proposed" if pending_ids else "active"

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
                # A replacement is at least as sensitive as what it would replace.
                data_class = highest(
                    row["data_class"] for row in conn.execute(
                        "SELECT data_class FROM memories "
                        "WHERE workspace_id = %s AND id = ANY(%s::UUID[])",
                        (turn.workspace_id, pending_ids),
                    ).fetchall()
                )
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
                        status,
                        embedding,
                        metadata,
                        data_class
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::VECTOR({self.embedding_dimension}), %s, %s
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
                        new_status,
                        vector,
                        Jsonb(
                            {
                                "rationale": memory_action.get("rationale", ""),
                                "conflict_memory_ids": memory_action.get(
                                    "conflict_memory_ids", []
                                ),
                                "replaces": [str(value) for value in pending_ids],
                            }
                        ),
                        data_class,
                    ),
                )
                record_event(
                    conn,
                    turn.workspace_id,
                    "owner",
                    "memory_proposed" if pending_ids else "memory_stored",
                    details={
                        "memory_id": str(new_memory_id),
                        "memory_type": memory_action["memory_type"],
                        "replaces": [str(value) for value in pending_ids],
                    },
                )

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
                    status,
                    embed_ms,
                    search_ms,
                    plan_ms,
                    input_tokens,
                    output_tokens,
                    embedding_tokens
                )
                VALUES (%s, %s, %s, %s, %s::UUID[], %s, %s, %s, %s, 'completed',
                        %s, %s, %s, %s, %s, %s)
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
                    *metric_values(metrics),
                ),
            )

            return {
                "assistant_message_id": assistant_message_id,
                "agent_run_id": agent_run_id,
                "new_memory_id": new_memory_id,
                "pending_replacement_ids": pending_ids,
            }

        return self._run_transaction(operation)

    def _authorize_change(
        self, conn: Connection[Any], workspace_id: UUID, token: str
    ) -> str:
        """Who may approve, reject or reclassify a decision. Returns the audit actor.

        The workspace key, until the workspace has an approver. From then on, only an approver.
        """
        if not has_approver(conn, workspace_id):
            self._verify_workspace(conn, workspace_id, token)
            return "owner"
        member = find_member(conn, workspace_id, self._token_hash(token))
        if member is not None and member["role"] == "approver":
            return member_actor(member["role"], member["name"], member["signed_in"])
        if member is None:
            self._verify_workspace(conn, workspace_id, token)  # a wrong key is just wrong
        raise ApproverRequired("This workspace has an approver, so this needs the approver key.")

    def classify_memory(
        self, workspace_id: UUID, token: str, memory_id: UUID, data_class: str
    ) -> dict[str, Any]:
        def operation(conn: Connection[Any]) -> dict[str, Any]:
            actor = self._authorize_change(conn, workspace_id, token)
            row = conn.execute(
                "SELECT data_class FROM memories WHERE id = %s AND workspace_id = %s FOR UPDATE",
                (memory_id, workspace_id),
            ).fetchone()
            if row is None:
                raise MemoryNotFoundError("Memory not found in this workspace")
            if row["data_class"] != data_class:
                conn.execute(
                    "UPDATE memories SET data_class = %s, updated_at = now() "
                    "WHERE id = %s AND workspace_id = %s",
                    (data_class, memory_id, workspace_id),
                )
                record_event(
                    conn, workspace_id, actor, "memory_classified",
                    details={"memory_id": str(memory_id), "from": row["data_class"],
                             "to": data_class},
                )
            return {"memory_id": memory_id, "data_class": data_class}

        return self._run_transaction(operation)

    def resolve_proposal(
        self, workspace_id: UUID, token: str, memory_id: UUID, approve: bool
    ) -> dict[str, Any]:
        """Apply or discard a change that is waiting for a person."""

        def operation(conn: Connection[Any]) -> dict[str, Any]:
            actor = self._authorize_change(conn, workspace_id, token)
            row = conn.execute(
                """
                SELECT status, metadata
                FROM memories
                WHERE id = %s AND workspace_id = %s
                FOR UPDATE
                """,
                (memory_id, workspace_id),
            ).fetchone()
            if row is None:
                raise MemoryNotFoundError("Memory not found in this workspace")
            if row["status"] != "proposed":
                raise MemoryConflictError(f"This proposal is already {row['status']}.")

            superseded_ids: list[UUID] = []
            if approve:
                replaces = {UUID(value) for value in row["metadata"].get("replaces", [])}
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
                    (memory_id, workspace_id, list(replaces)),
                ).fetchall()
                superseded_ids = [updated["id"] for updated in updated_rows]
                # Fewer rows means another proposal got there first. Raising rolls
                # everything back, so two replacements cannot both become active.
                if len(superseded_ids) != len(replaces):
                    raise MemoryConflictError(
                        "The decision this would replace has since changed. "
                        "Reject this proposal and send your message again."
                    )

            status = "active" if approve else "rejected"
            conn.execute(
                """
                UPDATE memories
                SET status = %s, updated_at = now()
                WHERE id = %s AND workspace_id = %s
                """,
                (status, memory_id, workspace_id),
            )
            record_event(
                conn,
                workspace_id,
                actor,
                "memory_approved" if approve else "memory_rejected",
                details={
                    "memory_id": str(memory_id),
                    "superseded": [str(value) for value in superseded_ids],
                },
            )
            return {
                "memory_id": memory_id,
                "status": status,
                "superseded_memory_ids": superseded_ids,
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
        metrics: dict[str, int] | None = None,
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
                    error_code,
                    embed_ms,
                    search_ms,
                    plan_ms,
                    input_tokens,
                    output_tokens,
                    embedding_tokens
                )
                VALUES (%s, %s, %s, ARRAY[]::UUID[], '{}'::JSONB, %s, %s, %s, 'failed', %s,
                        %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    turn.conversation_id,
                    turn.user_message_id,
                    model_id,
                    embedding_model_id,
                    latency_ms,
                    error_code[:120],
                    *metric_values(metrics),
                ),
            )
            return run_id

        return self._run_transaction(operation)

    def usage_summary(self, workspace_id: UUID, token: str, hours: int) -> dict[str, Any]:
        """Speed and token totals for one workspace's recent agent runs."""
        with self._get_pool().connection() as conn:
            self._verify_workspace(conn, workspace_id, token)
            row = conn.execute(
                """
                SELECT
                    count(*) AS turns,
                    count(*) FILTER (WHERE r.status = 'failed') AS failed_turns,
                    percentile_disc(0.5) WITHIN GROUP (ORDER BY r.latency_ms)
                        AS median_latency_ms,
                    percentile_disc(0.95) WITHIN GROUP (ORDER BY r.latency_ms)
                        AS p95_latency_ms,
                    avg(r.embed_ms) AS avg_embed_ms,
                    avg(r.search_ms) AS avg_search_ms,
                    avg(r.plan_ms) AS avg_plan_ms,
                    coalesce(sum(r.input_tokens), 0) AS input_tokens,
                    coalesce(sum(r.output_tokens), 0) AS output_tokens,
                    coalesce(sum(r.embedding_tokens), 0) AS embedding_tokens
                FROM agent_runs AS r
                JOIN conversations AS c ON c.id = r.conversation_id
                WHERE c.workspace_id = %s
                  AND r.created_at >= now() - (%s::INT8 * INTERVAL '1 hour')
                  -- Runs from before tokens were recorded would look free, so leave them out.
                  AND r.embed_ms IS NOT NULL
                """,
                (workspace_id, hours),
            ).fetchone()
        assert row is not None
        return {key: None if value is None else round(value) for key, value in row.items()}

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
