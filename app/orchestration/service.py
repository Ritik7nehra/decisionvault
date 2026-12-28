"""The department agent: plan a goal, check permissions, run what may run, and stop for people.

A planner only proposes. Roles, tools, scopes and approval are decided here and in catalog.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from app.agent import DecisionAgent
from app.ai import AIService
from app.classes import DEFAULT_CLASS, READER_CLEARANCE, allowed
from app.db import RateLimitError, member_actor
from app.orchestration.catalog import TOOLS, Policy
from app.orchestration.connectors import Connectors, ToolCall
from app.orchestration.jira import OutcomeUnknown
from app.orchestration.planner import MAX_TASKS, Planner, PlanRejected, validate_plan
from app.orchestration.redact import redact, redact_secrets
from app.orchestration.states import DEAD_ENDS, FINISHED_RUN
from app.orchestration.store import OrchestrationConflict, RunNotFound, Store
from app.usage import track_usage

logger = logging.getLogger("decisionvault")

PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset({"read", "run", "control", "members"}),
    "operator": frozenset({"read", "run", "control"}),
    # An approver cannot ask for work, so nobody approves their own request.
    "approver": frozenset({"read", "control", "approve", "members"}),
    "viewer": frozenset({"read"}),
}
MAX_ATTEMPTS = 3
ACTIVE = ("planned", "running", "waiting", "failed")


class PermissionDenied(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    workspace_id: UUID
    role: str
    name: str
    member_id: UUID | None = None
    signed_in: bool = False

    @property
    def actor(self) -> str:
        if self.member_id is None:
            return "owner"
        return member_actor(self.role, self.name, self.signed_in)

    def require(self, permission: str) -> None:
        if permission not in PERMISSIONS[self.role]:
            raise PermissionDenied(f"The {self.role} key does not have '{permission}' permission.")


def action_hash(tool: str, arguments: dict[str, Any]) -> str:
    """What an approval is tied to: this tool with exactly these arguments."""
    text = json.dumps([tool, arguments], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def idempotency_key(run_id: UUID, tool: str, arguments: dict[str, Any]) -> str:
    return hashlib.sha256(f"{run_id}:{action_hash(tool, arguments)}".encode()).hexdigest()


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


class OrchestrationService:
    def __init__(
        self,
        *,
        store: Store,
        planner: Planner,
        connectors: Connectors,
        ai_service: AIService,
        policy: Policy,
        limit_per_workspace_hourly: int = 20,
        limit_daily: int = 200,
        stale_task_seconds: int = 120,
        member_key_days: int = 90,
        sign_in_enabled: bool = False,
    ) -> None:
        self.store = store
        self.planner = planner
        self.connectors = connectors
        self.ai_service = ai_service
        self.policy = policy
        self.limit_per_workspace_hourly = limit_per_workspace_hourly
        self.limit_daily = limit_daily
        self.stale_task_seconds = stale_task_seconds
        self.member_key_days = member_key_days
        self.sign_in_enabled = sign_in_enabled

    # ---------- identity ----------

    def principal(self, workspace_id: UUID, token: str) -> Principal:
        role, member_id, name, signed_in = self.store.authenticate(workspace_id, token)
        return Principal(workspace_id, role, name, member_id, signed_in)

    def add_member(
        self, principal: Principal, name: str, role: str, email: str | None = None
    ) -> tuple[UUID, str | None]:
        """A key for them, or, given an email address, an invitation to sign in instead."""
        principal.require("members")
        if email is not None and not self.sign_in_enabled:
            raise OrchestrationConflict("Sign-in is not set up on this server.")
        # The owner can set up the first approver. After that only an approver can add one,
        # so a leaked or automated workspace token cannot make itself an approver.
        first_only = role == "approver" and principal.role != "approver"
        key = secrets.token_urlsafe(32)
        member_id = self.store.add_member(
            principal.workspace_id, " ".join(name.split()), role, key, principal.actor,
            only_first_approver=first_only, days=self.member_key_days,
            email=email.strip().lower() if email else None,
        )
        # Someone who signs in never sees the key made for their row.
        return member_id, None if email else key

    def list_members(self, principal: Principal) -> list[dict[str, Any]]:
        principal.require("read")
        members = self.store.list_members(principal.workspace_id)
        if "members" not in PERMISSIONS[principal.role]:
            members = [{**member, "email": None} for member in members]
        return members

    def revoke_member(self, principal: Principal, member_id: UUID) -> None:
        principal.require("members")
        roles = ("operator", "viewer")
        if principal.role == "approver":
            roles += ("approver",)
        self.store.revoke_member(principal.workspace_id, member_id, principal.actor, roles)

    def _violations(self, workspace_id: UUID, role: str, tool: str, arguments: dict) -> list[str]:
        found = self.policy.violations(role, tool, arguments)
        project = self.connectors.jira_project(workspace_id)
        if tool == "jira.create_issue" and project and arguments.get("project") != project:
            found.append(f"only the Jira project {project} may be written to")
        return found

    # ---------- planning ----------

    def _check_limits(self, workspace_id: UUID) -> None:
        hourly, daily = self.store.recent_plans(workspace_id)
        if hourly >= self.limit_per_workspace_hourly:
            raise RateLimitError("This workspace reached its hourly limit of plans.")
        if daily >= self.limit_daily:
            raise RateLimitError("This demo reached its daily limit of plans.")

    def _approved_decisions(self, workspace_id: UUID, text: str) -> list[dict[str, Any]]:
        return self.store.database.related_memories(
            workspace_id, self.ai_service.embed(text), 5, text=text
        )

    def _conflicts(self, goal: str, decisions: list[dict[str, Any]]) -> list[dict[str, str]]:
        """Reuse the chat agent's contradiction check against the approved decisions."""
        if not decisions:
            return []
        memories = [{**item, "label": f"M{i}"} for i, item in enumerate(decisions, start=1)]
        raw = self.ai_service.plan(message=goal, history=[], memories=memories)
        flagged = DecisionAgent._normalize_plan(raw, memories, goal).memory_action
        return [
            {"subject": item["subject"], "content": item["content"],
             "data_class": item["data_class"]}
            for item in memories
            if str(item["id"]) in flagged.conflict_memory_ids
        ]

    def _plan(self, principal: Principal, goal: str) -> dict[str, Any]:
        self._check_limits(principal.workspace_id)
        started = time.perf_counter()
        with track_usage() as usage:
            decisions = self._approved_decisions(principal.workspace_id, goal)
            conflicts = self._conflicts(goal, decisions)
            try:
                project = self.connectors.jira_project(principal.workspace_id) or "ENG"
                plan = validate_plan(self.planner.plan(goal, decisions, project=project))
            except PlanRejected as exc:
                self.store.record(principal.workspace_id, principal.actor, "plan_rejected",
                                  {"planner": self.planner.name, "reasons": exc.reasons})
                raise

        tasks = []
        for item in plan.tasks:
            tool = TOOLS[item.tool]
            arguments = {key: _clean(value) for key, value in item.arguments.items()}
            violations = self._violations(
                principal.workspace_id, item.role, item.tool, arguments
            )
            reason = f"{item.tool} is a {item.role} tool. Risk: {tool.risk}. " + (
                "Needs an approver." if tool.needs_approval else "Runs without approval."
            )
            if violations:
                reason += " Blocked: " + "; ".join(violations) + "."
            tasks.append(
                {
                    "step": item.id,
                    "title": redact_secrets(item.title),
                    "role": item.role,
                    "tool": item.tool,
                    "arguments": arguments,
                    "depends_on": item.depends_on,
                    "status": "blocked" if violations else "pending",
                    "needs_approval": tool.needs_approval,
                    "routing_reason": reason,
                    "action_hash": action_hash(item.tool, arguments),
                    "error": "; ".join(violations)[:300] or None,
                }
            )
        return {
            "goal": goal,
            "planner": self.planner.name,
            "notes": {"notes": redact(plan.notes), "conflicts": conflicts},
            "usage": asdict(usage),
            "planning_ms": int((time.perf_counter() - started) * 1000),
            "tasks": tasks,
        }

    def create(
        self, principal: Principal, goal: str, request_key: str | None = None
    ) -> dict[str, Any]:
        """Plan only. Nothing is executed until someone starts the run."""
        principal.require("run")
        goal = redact_secrets(goal.strip())
        if request_key:
            existing = self.store.run_for_request(principal.workspace_id, request_key)
            if existing is not None:
                if existing["goal"] != goal:
                    raise OrchestrationConflict("That request key was used for another goal.")
                return self.get(principal, existing["id"])
        planned = self._plan(principal, goal)
        run_id = self.store.create_run(
            principal.workspace_id, principal.actor, request_key=request_key, **planned
        )
        return self.get(principal, run_id)

    def revise(self, principal: Principal, run_id: UUID, goal: str) -> dict[str, Any]:
        principal.require("run")
        run = self.store.get_run(principal.workspace_id, run_id)
        if run["status"] in FINISHED_RUN:
            raise OrchestrationConflict(f"The run is {run['status']}.")
        planned = self._plan(principal, redact_secrets(goal.strip()))
        self.store.revise_run(principal.workspace_id, run_id, principal.actor, **planned)
        return self.get(principal, run_id)

    # ---------- reading ----------

    def get(self, principal: Principal, run_id: UUID) -> dict[str, Any]:
        principal.require("read")
        run = self.store.get_run(principal.workspace_id, run_id)
        for task in run["tasks"]:
            tool = TOOLS.get(task["tool"])
            task["risk"] = tool.risk if tool else "irreversible"
            # What happened, if it has run; otherwise what would happen now.
            task["simulated"] = (task.get("result") or {}).get(
                "simulated",
                (tool.simulated if tool else True)
                and not self.connectors.is_real(principal.workspace_id, task["tool"]),
            )
        notes = run.pop("notes")
        clearance = READER_CLEARANCE[principal.role]

        def shown(item: dict[str, Any]) -> bool:
            return allowed(item.get("data_class", DEFAULT_CLASS), clearance)

        for task in run["tasks"]:
            result = task.get("result")
            if task["tool"] == "memory.search" and result and "decisions" in result:
                task["result"] = {
                    **result, "decisions": [item for item in result["decisions"] if shown(item)]
                }
        conflicts = [item for item in notes.get("conflicts", []) if shown(item)]
        return {**run, "notes": notes.get("notes", []), "conflicts": conflicts}

    def runs(self, principal: Principal, limit: int = 20) -> list[dict[str, Any]]:
        principal.require("read")
        return self.store.list_runs(principal.workspace_id, limit)

    def handoffs(self, principal: Principal) -> list[dict[str, Any]]:
        principal.require("run")
        return self.store.handoffs(principal.workspace_id)

    # ---------- running ----------

    def advance(self, principal: Principal, run_id: UUID) -> dict[str, Any]:
        """Start, or carry on: run every task that is ready and allowed."""
        principal.require("run")
        self.store.move_run(principal.workspace_id, run_id, principal.actor,
                            allowed=ACTIVE, new="running", event="run_started")
        self._execute(principal.workspace_id, run_id)
        return self.get(principal, run_id)

    def _carry_on(self, principal: Principal, run_id: UUID) -> dict[str, Any]:
        """After a person acts, continue a run that had already been started."""
        run = self.store.get_run(principal.workspace_id, run_id)
        if run["status"] in ("running", "waiting", "failed"):
            self.store.move_run(principal.workspace_id, run_id, principal.actor,
                                allowed=("running", "waiting", "failed"), new="running",
                                event="run_continued")
            self._execute(principal.workspace_id, run_id)
        return self.get(principal, run_id)

    def control(self, principal: Principal, run_id: UUID, action: str) -> dict[str, Any]:
        principal.require("control")
        workspace_id, actor = principal.workspace_id, principal.actor
        if action == "pause":
            self.store.move_run(workspace_id, run_id, actor, allowed=(*ACTIVE, "paused"),
                                new="paused", event="run_paused")
        elif action == "resume":
            self.store.move_run(workspace_id, run_id, actor, allowed=("paused",),
                                new="running", event="run_resumed")
            self._execute(workspace_id, run_id)
        elif action == "cancel":
            self.store.move_run(workspace_id, run_id, actor, allowed=(*ACTIVE, "paused"),
                                new="cancelled", event="run_cancelled")
        else:
            raise ValueError("action must be pause, resume or cancel")
        return self.get(principal, run_id)

    def decide(
        self, principal: Principal, run_id: UUID, task_id: UUID, *, approve: bool,
        action_hash: str, reason: str = "",
    ) -> dict[str, Any]:
        principal.require("approve")
        assert principal.member_id is not None  # only members can have the approver role
        self.store.decide(
            principal.workspace_id, run_id, task_id, member_id=principal.member_id,
            actor=principal.actor, approve=approve, action_hash=action_hash, reason=reason,
        )
        return self._carry_on(principal, run_id)

    def retry(self, principal: Principal, run_id: UUID, task_id: UUID) -> dict[str, Any]:
        principal.require("control")
        run = self.store.get_run(principal.workspace_id, run_id)
        task = next((item for item in run["tasks"] if item["id"] == task_id), None)
        if task is None:
            raise RunNotFound("No such task in this run")
        # An interrupted write may turn out to have happened; then there is nothing to redo.
        recovered = self._recover(principal.workspace_id, run_id)
        if (principal.workspace_id, run_id, task_id) not in recovered:
            self.store.retry(
                principal.workspace_id, run_id, task_id, actor=principal.actor,
                key=idempotency_key(run_id, task["tool"], task["arguments"]),
                may_clear_doubt="approve" in PERMISSIONS[principal.role],
                max_attempts=MAX_ATTEMPTS,
            )
        return self._carry_on(principal, run_id)

    def report(
        self, principal: Principal, run_id: UUID, task_id: UUID, *, succeeded: bool,
        summary: str,
    ) -> dict[str, Any]:
        """A person's own agent says how the work it was handed went."""
        principal.require("run")
        self.store.report(
            principal.workspace_id, run_id, task_id, actor=principal.actor,
            succeeded=succeeded, summary=redact(summary.strip()),
        )
        return self._carry_on(principal, run_id)

    # ---------- recovery ----------

    def _recover(
        self, workspace_id: UUID | None = None, run_id: UUID | None = None
    ) -> set[tuple[UUID, UUID, UUID]]:
        """Ask the outside system about writes with no recorded outcome. Creates nothing."""
        recovered = set()
        for call in self.store.unresolved_calls(
            "jira.create_issue", self.stale_task_seconds, workspace_id, run_id
        ):
            try:
                found = self.connectors.find(
                    ToolCall(call["workspace_id"], call["role"], call["tool"], call["arguments"],
                             call["idempotency_key"])
                )
            except Exception as exc:
                logger.warning("Could not check %s (%s)", call["tool"], exc.__class__.__name__)
                continue
            if found is not None and self.store.recover(call, redact(found)):
                recovered.add((call["workspace_id"], call["run_id"], call["task_id"]))
        return recovered

    def recover_all(self) -> int:
        """For the worker: record what did happen, then carry those runs on."""
        recovered = self._recover()
        for workspace_id, run_id in {(item[0], item[1]) for item in recovered}:
            status = self.store.get_run(workspace_id, run_id)["status"]
            if status in ("running", "waiting", "failed"):
                self.store.move_run(workspace_id, run_id, "system",
                                    allowed=("running", "waiting", "failed"), new="running",
                                    event="run_continued")
                self._execute(workspace_id, run_id)
        return len(recovered)

    def _execute(self, workspace_id: UUID, run_id: UUID) -> None:
        self._recover(workspace_id, run_id)
        self.store.fail_stale(workspace_id, run_id, self.stale_task_seconds)
        # Each pass moves at least one task or stops, so this bound is never the limit.
        for _ in range(MAX_TASKS * 2):
            run = self.store.get_run(workspace_id, run_id)
            if run["status"] != "running":  # paused or cancelled while we worked
                return
            tasks = [task for task in run["tasks"] if task["plan_version"] == run["plan_version"]]
            status = {task["step"]: task["status"] for task in tasks}
            progressed = False
            for task in tasks:
                if task["status"] not in ("pending", "approved"):
                    continue
                needed = [status[step] for step in task["depends_on"]]
                if any(item in DEAD_ENDS for item in needed):
                    progressed |= self.store.change_task(
                        workspace_id, task, "system", "skipped", "task_skipped"
                    )
                elif all(item == "succeeded" for item in needed):
                    progressed |= self._run_task(workspace_id, task)
            if not progressed:
                break
        self.store.settle(workspace_id, run_id)

    def _run_task(self, workspace_id: UUID, task: dict[str, Any]) -> bool:
        """Returns whether anything changed."""
        tool = TOOLS[task["tool"]]
        actor = f"agent:{task['role']}"
        # Checked again here: the configuration may have changed since the plan was made.
        violations = self._violations(
            workspace_id, task["role"], task["tool"], task["arguments"]
        )
        if violations:
            return self.store.change_task(
                workspace_id, task, actor, "blocked", "policy_denied",
                error="; ".join(violations)[:300],
            )
        key = idempotency_key(task["run_id"], task["tool"], task["arguments"])
        done = self.store.succeeded_call(workspace_id, key)
        if done is not None:
            return self.store.change_task(
                workspace_id, task, actor, "succeeded", "tool_call_reused", result=done["result"]
            )
        if tool.needs_approval and task["status"] != "approved":
            return self.store.change_task(
                workspace_id, task, actor, "awaiting_approval", "approval_requested",
                details={"action_hash": task["action_hash"], "arguments": task["arguments"]},
            )

        outcome = self.store.claim(workspace_id, task, key)
        if outcome == "lost":
            return False
        if outcome == "in_doubt":
            return self.store.change_task(
                workspace_id, task, "system", "failed", "tool_call_in_doubt",
                error="outcome_unknown",
            )

        started = time.perf_counter()
        try:
            result = self.connectors.execute(
                ToolCall(workspace_id, task["role"], task["tool"], task["arguments"], key)
            )
        except Exception as exc:
            # The class name only: a provider's message can carry request details.
            logger.warning("Tool %s failed (%s)", task["tool"], exc.__class__.__name__)
            unknown = isinstance(exc, OutcomeUnknown)
            self.store.finish(
                workspace_id, task, key, "unknown" if unknown else "failed",
                error="outcome_unknown" if unknown else exc.__class__.__name__,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            return True
        self.store.finish(
            workspace_id, task, key,
            "handed_off" if task["tool"] == "agent.handoff" else "succeeded",
            # Connector output is data: it is stored and shown, never read as instructions.
            result=redact(result), latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return True
