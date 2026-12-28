"""The states a run and its tasks can be in, and the only moves between them."""

from __future__ import annotations

from collections.abc import Iterable

FINISHED_RUN = frozenset({"completed", "partial", "cancelled"})

RUN_MOVES: dict[str, frozenset[str]] = {
    "planned": frozenset({"running", "paused", "cancelled"}),
    "running": frozenset(
        {"waiting", "completed", "partial", "failed", "paused", "cancelled", "planned"}
    ),
    "waiting": frozenset(
        {"running", "completed", "partial", "failed", "paused", "cancelled", "planned"}
    ),
    "paused": frozenset({"running", "cancelled", "planned"}),
    "failed": frozenset({"running", "paused", "cancelled", "planned"}),
    "completed": frozenset(),
    "partial": frozenset(),
    "cancelled": frozenset(),
}

TASK_MOVES: dict[str, frozenset[str]] = {
    "pending": frozenset(
        {"awaiting_approval", "running", "succeeded", "failed", "blocked", "skipped",
         "cancelled"}
    ),
    "awaiting_approval": frozenset(
        {"approved", "rejected", "succeeded", "blocked", "cancelled"}
    ),
    "approved": frozenset({"running", "succeeded", "failed", "blocked", "cancelled"}),
    "running": frozenset({"succeeded", "failed", "handed_off"}),
    "handed_off": frozenset({"succeeded", "failed", "cancelled"}),
    # "succeeded" only when an interrupted write is later found to have happened.
    "failed": frozenset({"pending", "cancelled", "succeeded"}),
    "succeeded": frozenset(),
    "rejected": frozenset(),
    "blocked": frozenset(),
    "skipped": frozenset(),
    "cancelled": frozenset(),
}

# A task that depends on one of these can never run. "failed" is not here: it can be retried.
DEAD_ENDS = frozenset({"rejected", "blocked", "skipped", "cancelled"})


class InvalidMove(RuntimeError):
    pass


def check_move(moves: dict[str, frozenset[str]], old: str, new: str) -> None:
    if new != old and new not in moves[old]:
        raise InvalidMove(f"Cannot go from {old} to {new}.")


def run_status(task_statuses: Iterable[str]) -> str:
    """What a run that is being executed should show, given its tasks."""
    statuses = [status for status in task_statuses if status != "cancelled"]
    if "running" in statuses:
        return "running"
    if "awaiting_approval" in statuses or "handed_off" in statuses:
        return "waiting"
    if "failed" in statuses:
        return "failed"
    if any(status in ("pending", "approved") for status in statuses):
        return "running"
    if all(status == "succeeded" for status in statuses):
        return "completed"
    return "partial"
