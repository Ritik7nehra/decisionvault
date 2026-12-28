"""Data classes on recorded decisions, and who may be shown each.

The classes limit what the task agents and member keys are given. The workspace key is the
owner's and still reads everything, and so does the chat agent working for it.
"""

from __future__ import annotations

from collections.abc import Iterable

# Least sensitive first.
CLASSES = ("public", "internal", "confidential", "restricted")
DEFAULT_CLASS = "internal"
# No task agent is given "restricted"; this is the most any of them, or the planner, may see.
AGENT_MAXIMUM = "confidential"
# The most sensitive class shown to each kind of key when it reads a run.
READER_CLEARANCE = {
    "owner": "restricted",
    "approver": "restricted",
    "operator": "confidential",
    "viewer": "internal",
}


def allowed(data_class: str, clearance: str) -> bool:
    return CLASSES.index(data_class) <= CLASSES.index(clearance)


def highest(classes: Iterable[str]) -> str:
    return max(classes, key=CLASSES.index, default=DEFAULT_CLASS)
