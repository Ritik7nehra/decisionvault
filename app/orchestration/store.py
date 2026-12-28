"""SQL for orchestration. Each method is one transaction, audit record included."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.audit import record_event
from app.db import Database, WorkspaceAuthenticationError, find_member, has_approver
from app.orchestration.catalog import TOOLS
from app.orchestration.redact import redact_secrets
from app.orchestration.states import (
    FINISHED_RUN,
    RUN_MOVES,
    TASK_MOVES,
    check_move,
    run_status,
)


class RunNotFound(LookupError):
    pass


class OrchestrationConflict(RuntimeError):
    """What was asked no longer fits the state of the run."""


class _Abort(Exception):
    """Roll a claim back."""


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


_UNFINISHED_TASKS = ("pending", "awaiting_approval", "approved", "handed_off", "failed")


class Store:
    def __init__(self, database: Database) -> None:
        self.database = database

    # ---------- who is asking ----------

    def authenticate(
        self, workspace_id: UUID, token: str
    ) -> tuple[str, UUID | None, str, bool]:
        """(role, member id, name, signed in) for the workspace token or a member's key."""
        digest = hash_key(token)
        with self.database.connection() as conn:
            row = conn.execute(
                "SELECT access_token_hash FROM workspaces WHERE id = %s", (workspace_id,)
            ).fetchone()
            if row is not None and secrets.compare_digest(row["access_token_hash"], digest):
                return "owner", None, "owner", False
            member = find_member(conn, workspace_id, digest)
        if member is None:
            raise WorkspaceAuthenticationError("Invalid workspace credentials")
        return member["role"], member["id"], member["name"], member["signed_in"]

    def add_member(
        self, workspace_id: UUID, name: str, role: str, key: str, actor: str,
        *, only_first_approver: bool, days: int, email: str | None = None,
    ) -> UUID:
        member_id = uuid4()

        def operation(conn: Connection[Any]) -> UUID:
            if only_first_approver and has_approver(conn, workspace_id):
                raise OrchestrationConflict(
                    "This workspace already has an approver. Only an approver can add another. "
                    "If that key has expired, the operator can run scripts/reset_approvers.py."
                )
            if email is not None and conn.execute(
                """
                SELECT 1 FROM workspace_members
                WHERE workspace_id = %s AND email = %s AND revoked_at IS NULL
                """,
                (workspace_id, email),
            ).fetchone():
                raise OrchestrationConflict("That email address has already been added.")
            conn.execute(
                """
                INSERT INTO workspace_members
                    (id, workspace_id, name, role, key_hash, email, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, now() + %s::INT * INTERVAL '1 day')
                """,
                (member_id, workspace_id, name, role, hash_key(key), email, days),
            )
            record_event(conn, workspace_id, actor, "member_added",
                         details={"member_id": str(member_id), "role": role,
                                  "signs_in": email is not None})
            return member_id

        return self.database.run_transaction(operation)

    def list_members(self, workspace_id: UUID) -> list[dict[str, Any]]:
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT id, name, role, created_at, revoked_at, email,
                       email IS NOT NULL AS signs_in,
                       -- someone who signs in holds no key; their sessions expire instead
                       CASE WHEN email IS NULL THEN expires_at END AS expires_at
                FROM workspace_members
                WHERE workspace_id = %s ORDER BY created_at
                """,
                (workspace_id,),
            ).fetchall()

    def revoke_member(
        self, workspace_id: UUID, member_id: UUID, actor: str, roles: tuple[str, ...]
    ) -> None:
        def operation(conn: Connection[Any]) -> None:
            row = conn.execute(
                """
                UPDATE workspace_members SET revoked_at = now()
                WHERE id = %s AND workspace_id = %s AND revoked_at IS NULL AND role = ANY(%s)
                RETURNING id
                """,
                (member_id, workspace_id, list(roles)),
            ).fetchone()
            if row is None:
                raise OrchestrationConflict("There is no such key that you can revoke.")
            record_event(conn, workspace_id, actor, "member_revoked",
                         details={"member_id": str(member_id)})

        self.database.run_transaction(operation)

    # ---------- plans ----------

    def recent_plans(self, workspace_id: UUID) -> tuple[int, int]:
        """(this workspace in the last hour, everyone in the last day)."""
        with self.database.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    count(*) AS daily,
                    count(*) FILTER (
                        WHERE workspace_id = %s AND created_at > now() - INTERVAL '1 hour'
                    ) AS hourly
                FROM audit_events
                WHERE event IN ('run_created', 'plan_revised', 'plan_rejected')
                  AND created_at > now() - INTERVAL '24 hours'
                """,
                (workspace_id,),
            ).fetchone()
        return row["hourly"], row["daily"]

    def record(self, workspace_id: UUID, actor: str, event: str, details: dict) -> None:
        self.database.run_transaction(
            lambda conn: record_event(conn, workspace_id, actor, event, details=details)
        )

    def run_for_request(self, workspace_id: UUID, request_key: str) -> dict[str, Any] | None:
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT id, goal FROM orchestration_runs
                WHERE workspace_id = %s AND request_key = %s
                """,
                (workspace_id, request_key),
            ).fetchone()

    def _insert_tasks(
        self, conn: Connection[Any], workspace_id: UUID, run_id: UUID, version: int,
        tasks: list[dict[str, Any]],
    ) -> None:
        for position, task in enumerate(tasks):
            conn.execute(
                """
                INSERT INTO orchestration_tasks (
                    id, run_id, plan_version, position, step, title, role, tool, arguments,
                    depends_on, status, needs_approval, routing_reason, action_hash, error
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::STRING[], %s, %s, %s, %s, %s)
                """,
                (
                    uuid4(), run_id, version, position, task["step"], task["title"],
                    task["role"], task["tool"], Jsonb(task["arguments"]), task["depends_on"],
                    task["status"], task["needs_approval"], task["routing_reason"][:400],
                    task["action_hash"], task["error"],
                ),
            )
            record_event(
                conn, workspace_id, f"agent:{task['role']}",
                "policy_denied" if task["status"] == "blocked" else "task_assigned",
                run_id=run_id, step=task["step"],
                details={"tool": task["tool"], "reason": task["routing_reason"]},
            )

    def create_run(
        self, workspace_id: UUID, actor: str, *, goal: str, planner: str, notes: dict,
        request_key: str | None, usage: dict[str, int], planning_ms: int,
        tasks: list[dict[str, Any]],
    ) -> UUID:
        run_id = uuid4()

        def operation(conn: Connection[Any]) -> UUID:
            inserted = conn.execute(
                """
                INSERT INTO orchestration_runs (
                    id, workspace_id, goal, status, planner, notes, request_key,
                    input_tokens, output_tokens, embedding_tokens, planning_ms
                )
                VALUES (%s, %s, %s, 'planned', %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (workspace_id, request_key) DO NOTHING
                RETURNING id
                """,
                (
                    run_id, workspace_id, goal, planner, Jsonb(notes), request_key,
                    usage["input_tokens"], usage["output_tokens"], usage["embedding_tokens"],
                    planning_ms,
                ),
            ).fetchone()
            if inserted is None:  # the same request arrived twice at once
                return conn.execute(
                    """
                    SELECT id FROM orchestration_runs
                    WHERE workspace_id = %s AND request_key = %s
                    """,
                    (workspace_id, request_key),
                ).fetchone()["id"]
            record_event(conn, workspace_id, actor, "run_created", run_id=run_id,
                         details={"goal": goal, "planner": planner, "tasks": len(tasks)})
            self._insert_tasks(conn, workspace_id, run_id, 1, tasks)
            return run_id

        return self.database.run_transaction(operation)

    def revise_run(
        self, workspace_id: UUID, run_id: UUID, actor: str, *, goal: str, planner: str,
        notes: dict, usage: dict[str, int], planning_ms: int, tasks: list[dict[str, Any]],
    ) -> None:
        def operation(conn: Connection[Any]) -> None:
            run = self._lock_run(conn, workspace_id, run_id)
            check_move(RUN_MOVES, run["status"], "planned")
            existing = conn.execute(
                "SELECT status, step FROM orchestration_tasks WHERE run_id = %s", (run_id,)
            ).fetchall()
            if any(task["status"] == "running" for task in existing):
                raise OrchestrationConflict("A task is running. Revise when it has finished.")
            self._cancel_unfinished(conn, run_id)
            offset = len(existing)
            renamed = {task["step"]: f"t{offset + i}" for i, task in enumerate(tasks, start=1)}
            for task in tasks:
                task["step"] = renamed[task["step"]]
                task["depends_on"] = [renamed[step] for step in task["depends_on"]]
            version = run["plan_version"] + 1
            conn.execute(
                """
                UPDATE orchestration_runs
                SET goal = %s, status = 'planned', planner = %s, plan_version = %s, notes = %s,
                    input_tokens = input_tokens + %s, output_tokens = output_tokens + %s,
                    embedding_tokens = embedding_tokens + %s, planning_ms = %s,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    goal, planner, version, Jsonb(notes), usage["input_tokens"],
                    usage["output_tokens"], usage["embedding_tokens"], planning_ms, run_id,
                ),
            )
            record_event(conn, workspace_id, actor, "plan_revised", run_id=run_id,
                         details={"goal": goal, "plan_version": version})
            self._insert_tasks(conn, workspace_id, run_id, version, tasks)

        self.database.run_transaction(operation)

    # ---------- reading ----------

    def get_run(self, workspace_id: UUID, run_id: UUID) -> dict[str, Any]:
        with self.database.connection() as conn:
            run = conn.execute(
                "SELECT * FROM orchestration_runs WHERE id = %s AND workspace_id = %s",
                (run_id, workspace_id),
            ).fetchone()
            if run is None:
                raise RunNotFound("No such run in this workspace")
            tasks = conn.execute(
                """
                SELECT * FROM orchestration_tasks WHERE run_id = %s
                ORDER BY plan_version, position
                """,
                (run_id,),
            ).fetchall()
            audit = conn.execute(
                """
                SELECT actor, event, step, details, created_at FROM audit_events
                WHERE run_id = %s AND workspace_id = %s ORDER BY created_at, id
                """,
                (run_id, workspace_id),
            ).fetchall()
        return {**run, "tasks": tasks, "audit": audit}

    def list_runs(self, workspace_id: UUID, limit: int) -> list[dict[str, Any]]:
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT r.id, r.goal, r.status, r.plan_version, r.created_at, r.updated_at,
                    (SELECT count(*) FROM orchestration_tasks AS t
                     WHERE t.run_id = r.id AND t.status = 'awaiting_approval')
                        AS waiting_approvals
                FROM orchestration_runs AS r
                WHERE r.workspace_id = %s
                ORDER BY r.created_at DESC, r.id DESC
                LIMIT %s
                """,
                (workspace_id, limit),
            ).fetchall()

    def handoffs(self, workspace_id: UUID) -> list[dict[str, Any]]:
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT t.run_id, t.id AS task_id, t.title,
                    t.arguments->>'instructions' AS instructions
                FROM orchestration_tasks AS t
                JOIN orchestration_runs AS r ON r.id = t.run_id
                WHERE r.workspace_id = %s AND t.status = 'handed_off'
                ORDER BY t.updated_at
                LIMIT 50
                """,
                (workspace_id,),
            ).fetchall()

    def succeeded_call(self, workspace_id: UUID, key: str) -> dict[str, Any] | None:
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT result FROM tool_calls
                WHERE workspace_id = %s AND idempotency_key = %s AND status = 'succeeded'
                """,
                (workspace_id, key),
            ).fetchone()

    # ---------- moving things along ----------

    def _lock_run(self, conn: Connection[Any], workspace_id: UUID, run_id: UUID) -> dict:
        run = conn.execute(
            """
            SELECT status, plan_version FROM orchestration_runs
            WHERE id = %s AND workspace_id = %s FOR UPDATE
            """,
            (run_id, workspace_id),
        ).fetchone()
        if run is None:
            raise RunNotFound("No such run in this workspace")
        return run

    def _move_task(
        self, conn: Connection[Any], task_id: UUID, old: str, new: str, *,
        result: dict | None = None, error: str | None = None,
    ) -> bool:
        """Change a task only if it is still in the state the caller saw."""
        check_move(TASK_MOVES, old, new)
        row = conn.execute(
            """
            UPDATE orchestration_tasks
            SET status = %s, result = coalesce(%s, result), error = %s,
                attempts = attempts + %s, updated_at = now()
            WHERE id = %s AND status = %s
            RETURNING id
            """,
            (
                new, None if result is None else Jsonb(result), error,
                1 if new == "running" else 0, task_id, old,
            ),
        ).fetchone()
        return row is not None

    def _set_run(self, conn: Connection[Any], run_id: UUID, old: str, new: str) -> None:
        check_move(RUN_MOVES, old, new)
        conn.execute(
            "UPDATE orchestration_runs SET status = %s, updated_at = now() WHERE id = %s",
            (new, run_id),
        )

    def move_run(
        self, workspace_id: UUID, run_id: UUID, actor: str, *, allowed: tuple[str, ...],
        new: str, event: str,
    ) -> None:
        def operation(conn: Connection[Any]) -> None:
            run = self._lock_run(conn, workspace_id, run_id)
            if run["status"] not in allowed:
                raise OrchestrationConflict(f"The run is {run['status']}.")
            if run["status"] == new:
                return
            self._set_run(conn, run_id, run["status"], new)
            if new == "cancelled":
                self._cancel_unfinished(conn, run_id)
            record_event(conn, workspace_id, actor, event, run_id=run_id)

        self.database.run_transaction(operation)

    def _cancel_unfinished(self, conn: Connection[Any], run_id: UUID) -> None:
        # A handoff that is withdrawn never happened, so it may be sent again later.
        conn.execute(
            """
            UPDATE tool_calls SET status = 'failed', updated_at = now()
            WHERE run_id = %s AND tool = 'agent.handoff' AND status = 'started'
            """,
            (run_id,),
        )
        conn.execute(
            """
            UPDATE orchestration_tasks SET status = 'cancelled', updated_at = now()
            WHERE run_id = %s AND status = ANY(%s)
            """,
            (run_id, list(_UNFINISHED_TASKS)),
        )

    def settle(self, workspace_id: UUID, run_id: UUID) -> None:
        """After executing, show what the run is now waiting for, or how it ended."""

        def operation(conn: Connection[Any]) -> None:
            run = self._lock_run(conn, workspace_id, run_id)
            if run["status"] != "running":
                return
            rows = conn.execute(
                "SELECT status FROM orchestration_tasks WHERE run_id = %s AND plan_version = %s",
                (run_id, run["plan_version"]),
            ).fetchall()
            new = run_status(row["status"] for row in rows)
            if new != "running":
                self._set_run(conn, run_id, "running", new)
                record_event(conn, workspace_id, "system", f"run_{new}", run_id=run_id)

        self.database.run_transaction(operation)

    def change_task(
        self, workspace_id: UUID, task: dict[str, Any], actor: str, new: str, event: str,
        *, result: dict | None = None, error: str | None = None, details: dict | None = None,
    ) -> bool:
        """A move that calls no tool: skip, block, ask for approval, or reuse a result."""

        def operation(conn: Connection[Any]) -> bool:
            if not self._move_task(
                conn, task["id"], task["status"], new, result=result, error=error
            ):
                return False
            record_event(conn, workspace_id, actor, event, run_id=task["run_id"],
                         step=task["step"], details={"tool": task["tool"], **(details or {})})
            return True

        return self.database.run_transaction(operation)

    def claim(self, workspace_id: UUID, task: dict[str, Any], key: str) -> str:
        """Take a task to execute: "claimed", "lost" to someone else, or "in_doubt".

        In one transaction: the run must still be running, a sensitive action must have an
        unused approval for exactly these arguments, and no other call may hold this key.
        """
        side_effect = TOOLS[task["tool"]].needs_approval
        run_id = task["run_id"]

        def operation(conn: Connection[Any]) -> str:
            if self._lock_run(conn, workspace_id, run_id)["status"] != "running":
                return "lost"
            if not self._move_task(conn, task["id"], task["status"], "running"):
                return "lost"
            if side_effect:
                used = conn.execute(
                    """
                    UPDATE orchestration_approvals SET used_at = now()
                    WHERE task_id = %s AND action_hash = %s AND decision = 'approved'
                      AND used_at IS NULL
                    RETURNING id
                    """,
                    (task["id"], task["action_hash"]),
                ).fetchall()
                if not used:
                    raise _Abort("lost")
            inserted = conn.execute(
                """
                INSERT INTO tool_calls (
                    workspace_id, run_id, task_id, idempotency_key, tool, status
                )
                VALUES (%s, %s, %s, %s, %s, 'started')
                ON CONFLICT (workspace_id, idempotency_key) DO NOTHING
                RETURNING id
                """,
                (workspace_id, run_id, task["id"], key, task["tool"]),
            ).fetchone()
            if inserted is None:
                # Take over a failed call, or an unfinished one that changes nothing.
                taken = conn.execute(
                    """
                    UPDATE tool_calls SET status = 'started', task_id = %s, updated_at = now()
                    WHERE workspace_id = %s AND idempotency_key = %s
                      AND (status = 'failed' OR (status = 'started' AND NOT %s))
                    RETURNING id
                    """,
                    (task["id"], workspace_id, key, side_effect),
                ).fetchone()
                if taken is None:
                    holder = conn.execute(
                        """
                        SELECT t.status FROM tool_calls AS c
                        JOIN orchestration_tasks AS t ON t.id = c.task_id
                        WHERE c.workspace_id = %s AND c.idempotency_key = %s
                        """,
                        (workspace_id, key),
                    ).fetchone()
                    in_flight = holder["status"] in ("running", "handed_off", "succeeded")
                    raise _Abort("lost" if in_flight else "in_doubt")
            record_event(conn, workspace_id, f"agent:{task['role']}", "tool_call_started",
                         run_id=run_id, step=task["step"],
                         details={"tool": task["tool"], "arguments": task["arguments"]})
            return "claimed"

        try:
            return self.database.run_transaction(operation)
        except _Abort as abort:
            return str(abort)

    def finish(
        self, workspace_id: UUID, task: dict[str, Any], key: str, status: str, *,
        result: dict | None = None, error: str | None = None, latency_ms: int = 0,
    ) -> None:
        """Record how a tool call ended. A handoff stays open until someone reports.

        So does "unknown": the write may have happened, and must not be sent again blindly.
        """
        ledger, moved, event = {
            "succeeded": ("succeeded", "succeeded", "tool_call_succeeded"),
            "failed": ("failed", "failed", "tool_call_failed"),
            "handed_off": ("started", "handed_off", "task_handed_off"),
            "unknown": ("started", "failed", "tool_call_in_doubt"),
        }[status]

        def operation(conn: Connection[Any]) -> None:
            self._move_task(conn, task["id"], "running", moved, result=result, error=error)
            # The call happened or did not, whatever became of the task meanwhile.
            conn.execute(
                """
                UPDATE tool_calls
                SET status = %s, result = %s, latency_ms = %s, updated_at = now()
                WHERE workspace_id = %s AND idempotency_key = %s
                """,
                (ledger, None if result is None else Jsonb(result), latency_ms,
                 workspace_id, key),
            )
            record_event(conn, workspace_id, f"agent:{task['role']}", event,
                         run_id=task["run_id"], step=task["step"],
                         details={"tool": task["tool"], "error": error,
                                  "latency_ms": latency_ms})

        self.database.run_transaction(operation)

    def fail_stale(self, workspace_id: UUID, run_id: UUID, seconds: int) -> None:
        """A task still 'running' long after any request could be was interrupted."""

        def operation(conn: Connection[Any]) -> None:
            rows = conn.execute(
                """
                SELECT id, step, tool FROM orchestration_tasks
                WHERE run_id = %s AND status = 'running'
                  AND updated_at <= now() - (%s::INT8 * INTERVAL '1 second')
                """,
                (run_id, seconds),
            ).fetchall()
            for row in rows:
                unknown = TOOLS[row["tool"]].needs_approval
                error = "outcome_unknown" if unknown else "interrupted"
                self._move_task(conn, row["id"], "running", "failed", error=error)
                if not unknown:
                    conn.execute(
                        "UPDATE tool_calls SET status = 'failed' WHERE task_id = %s", (row["id"],)
                    )
                record_event(conn, workspace_id, "system", "tool_call_interrupted",
                             run_id=run_id, step=row["step"],
                             details={"tool": row["tool"], "error": error})

        self.database.run_transaction(operation)

    # ---------- recovering interrupted writes ----------

    def unresolved_calls(
        self, tool: str, stale_seconds: int, workspace_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Writes that were started and whose outcome was never recorded."""
        with self.database.connection() as conn:
            return conn.execute(
                """
                SELECT c.workspace_id, c.run_id, c.task_id, c.idempotency_key, c.tool,
                    t.role, t.step, t.arguments, t.status
                FROM tool_calls AS c JOIN orchestration_tasks AS t ON t.id = c.task_id
                WHERE c.status = 'started' AND c.tool = %s
                  AND (%s::UUID IS NULL OR c.workspace_id = %s::UUID)
                  AND (%s::UUID IS NULL OR c.run_id = %s::UUID)
                  AND (
                    (t.status = 'failed' AND t.error = 'outcome_unknown')
                    OR (t.status = 'running'
                        AND t.updated_at <= now() - (%s::INT8 * INTERVAL '1 second'))
                  )
                ORDER BY c.created_at
                LIMIT 100
                """,
                (tool, workspace_id, workspace_id, run_id, run_id, stale_seconds),
            ).fetchall()

    def recover(self, call: dict[str, Any], result: dict[str, Any]) -> bool:
        """The write did happen: record it as done."""

        def operation(conn: Connection[Any]) -> bool:
            self._lock_run(conn, call["workspace_id"], call["run_id"])
            taken = conn.execute(
                """
                UPDATE tool_calls SET status = 'succeeded', result = %s, updated_at = now()
                WHERE workspace_id = %s AND idempotency_key = %s AND status = 'started'
                RETURNING id
                """,
                (Jsonb(result), call["workspace_id"], call["idempotency_key"]),
            ).fetchone()
            if taken is None:
                return False
            # A task cancelled meanwhile stays cancelled; the ledger still says it happened.
            if call["status"] in ("running", "failed"):
                self._move_task(conn, call["task_id"], call["status"], "succeeded", result=result)
            record_event(conn, call["workspace_id"], "system", "tool_call_recovered",
                         run_id=call["run_id"], step=call["step"],
                         details={"tool": call["tool"], "result": result})
            return True

        return self.database.run_transaction(operation)

    # ---------- people ----------

    def _lock_task(
        self, conn: Connection[Any], workspace_id: UUID, run_id: UUID, task_id: UUID
    ) -> tuple[dict, dict]:
        run = self._lock_run(conn, workspace_id, run_id)
        if run["status"] in FINISHED_RUN:
            raise OrchestrationConflict(f"The run is {run['status']}.")
        task = conn.execute(
            "SELECT * FROM orchestration_tasks WHERE id = %s AND run_id = %s FOR UPDATE",
            (task_id, run_id),
        ).fetchone()
        if task is None:
            raise RunNotFound("No such task in this run")
        return run, task

    def decide(
        self, workspace_id: UUID, run_id: UUID, task_id: UUID, *, member_id: UUID,
        actor: str, approve: bool, action_hash: str, reason: str,
    ) -> None:
        def operation(conn: Connection[Any]) -> None:
            _, task = self._lock_task(conn, workspace_id, run_id, task_id)
            if task["status"] != "awaiting_approval":
                raise OrchestrationConflict("This task is not waiting for approval.")
            if task["action_hash"] != action_hash:
                raise OrchestrationConflict("The action has changed. Read it again.")
            decision = "approved" if approve else "rejected"
            conn.execute(
                """
                INSERT INTO orchestration_approvals
                    (task_id, action_hash, decision, decided_by, reason)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (task_id, action_hash, decision, member_id, redact_secrets(reason)),
            )
            self._move_task(conn, task_id, "awaiting_approval", decision)
            record_event(
                conn, workspace_id, actor,
                "approval_granted" if approve else "approval_rejected",
                run_id=run_id, step=task["step"],
                details={"tool": task["tool"], "action_hash": action_hash, "reason": reason},
            )

        self.database.run_transaction(operation)

    def retry(
        self, workspace_id: UUID, run_id: UUID, task_id: UUID, *, actor: str, key: str,
        may_clear_doubt: bool, max_attempts: int,
    ) -> None:
        def operation(conn: Connection[Any]) -> None:
            _, task = self._lock_task(conn, workspace_id, run_id, task_id)
            if task["status"] != "failed":
                raise OrchestrationConflict("Only a failed task can be retried.")
            if task["attempts"] >= max_attempts:
                raise OrchestrationConflict("This task has used all its attempts.")
            if task["error"] == "outcome_unknown":
                if not may_clear_doubt:
                    raise OrchestrationConflict(
                        "The call may have happened. An approver has to check the target "
                        "system and then retry it."
                    )
                conn.execute(
                    """
                    UPDATE tool_calls SET status = 'failed', updated_at = now()
                    WHERE workspace_id = %s AND idempotency_key = %s AND status = 'started'
                    """,
                    (workspace_id, key),
                )
            self._move_task(conn, task_id, "failed", "pending")
            record_event(conn, workspace_id, actor, "task_retried", run_id=run_id,
                         step=task["step"], details={"previous_error": task["error"]})

        self.database.run_transaction(operation)

    def report(
        self, workspace_id: UUID, run_id: UUID, task_id: UUID, *, actor: str,
        succeeded: bool, summary: str,
    ) -> None:
        status = "succeeded" if succeeded else "failed"

        def operation(conn: Connection[Any]) -> None:
            _, task = self._lock_task(conn, workspace_id, run_id, task_id)
            if task["status"] != "handed_off":
                raise OrchestrationConflict("This task is not waiting for a report.")
            # The report is the agent's own claim. Nothing checks it.
            result = {"simulated": False, "reported_by": actor, "summary": summary}
            self._move_task(
                conn, task_id, "handed_off", status, result=result,
                error=None if succeeded else "reported_failed",
            )
            conn.execute(
                """
                UPDATE tool_calls SET status = %s, result = %s, updated_at = now()
                WHERE run_id = %s AND task_id = %s AND status = 'started'
                """,
                (status, Jsonb(result), run_id, task_id),
            )
            record_event(conn, workspace_id, actor, "handoff_reported", run_id=run_id,
                         step=task["step"], details={"outcome": status, "summary": summary})

        self.database.run_transaction(operation)
