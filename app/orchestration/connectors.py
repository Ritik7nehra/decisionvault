"""What the tools do. Searching decisions is real; enterprise systems are stand-ins by default.

The one exception is Jira (jira.py), when a deployment configures it, and then only for the one
workspace it names. Every other workspace keeps the stand-in, so a visitor to a shared server
cannot reach the owner's Jira.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from app.orchestration.catalog import ROLES
from app.orchestration.jira import TOOLS as JIRA_TOOLS
from app.orchestration.jira import Jira


@dataclass(frozen=True)
class ToolCall:
    workspace_id: UUID
    role: str
    tool: str
    arguments: dict[str, Any]
    idempotency_key: str


class Connectors(Protocol):
    def execute(self, call: ToolCall) -> dict[str, Any]: ...

    def is_real(self, workspace_id: UUID, tool: str) -> bool:
        """Whether this tool reaches an outside system for this workspace."""

    def find(self, call: ToolCall) -> dict[str, Any] | None:
        """For an interrupted write to an outside system: its result, if it did happen."""

    def jira_project(self, workspace_id: UUID) -> str | None:
        """The only Jira project this workspace may write to, if it is connected to one."""


_SANDBOX: dict[str, Callable[[dict[str, Any], int], dict[str, Any]]] = {
    "confluence.search": lambda args, n: {"results": [], "note": "No pages are connected."},
    "sharepoint.search": lambda args, n: {"results": [], "note": "No files are connected."},
    "jira.search": lambda args, n: {"issues": [], "note": "No project is connected."},
    "jira.create_issue": lambda args, n: {
        "key": f"{args['project']}-{n}",
        "url": f"https://jira.example.com/browse/{args['project']}-{n}",
        "state": "To Do",
    },
    "confluence.publish_page": lambda args, n: {
        "page_id": str(n),
        "url": f"https://confluence.example.com/spaces/{args['space']}/pages/{n}",
    },
    "teams.post_message": lambda args, n: {"message_id": f"teams-{n}", "channel": args["channel"]},
    "email.send": lambda args, n: {"message_id": f"mail-{n}", "accepted": len(args["to"])},
    "crm.get_account": lambda args, n: {"account": args["account"], "stage": "unknown"},
    "crm.update_account": lambda args, n: {
        "account": args["account"], "updated_field": args["field"],
    },
    "erp.get_budget": lambda args, n: {
        "cost_center": args["cost_center"], "available_usd": 10_000,
    },
    "erp.create_purchase_order": lambda args, n: {
        "po_number": f"PO-{n}", "state": "draft", "amount_usd": args["amount_usd"],
    },
    "qa.draft_test_plan": lambda args, n: {
        "cases": [
            f"Works as described: {args['feature']}",
            "Refuses input that is missing or wrong",
            "Leaves existing behaviour unchanged",
        ]
    },
}


class SandboxConnectors:
    """Stand-ins for everything, except Jira for the one workspace it is configured for."""

    def __init__(
        self,
        search_decisions: Callable[[UUID, str, str], list[dict[str, Any]]],
        jira: Jira | None = None,
    ) -> None:
        self.search_decisions = search_decisions
        self.jira = jira

    def is_real(self, workspace_id: UUID, tool: str) -> bool:
        return self.jira_project(workspace_id) is not None and tool in JIRA_TOOLS

    def jira_project(self, workspace_id: UUID) -> str | None:
        if self.jira is None or workspace_id != self.jira.workspace_id:
            return None
        return self.jira.project

    def find(self, call: ToolCall) -> dict[str, Any] | None:
        if call.tool != "jira.create_issue" or not self.is_real(call.workspace_id, call.tool):
            return None
        found = self.jira.find(call.idempotency_key)
        return None if found is None else {"simulated": False, **found, "found_existing": True}

    def execute(self, call: ToolCall) -> dict[str, Any]:
        if call.tool == "memory.search":
            # Each role is shown only the kinds of memory it needs, up to its clearance.
            role = ROLES[call.role]
            found = self.search_decisions(
                call.workspace_id, call.arguments["query"], role.clearance
            )
            return {
                "simulated": False,
                "decisions": [
                    {
                        "id": str(item["id"]),
                        "type": item["memory_type"],
                        "subject": item["subject"],
                        "content": item["content"],
                        "data_class": item["data_class"],
                    }
                    for item in found
                    if item["memory_type"] in role.knowledge
                ],
            }
        if call.tool == "agent.handoff":
            return {"simulated": False, "state": "waiting for a person's agent to report"}
        if self.is_real(call.workspace_id, call.tool):
            if call.tool == "jira.search":
                return {"simulated": False, "issues": self.jira.search(call.arguments["query"])}
            made = self.jira.create(call.arguments, call.idempotency_key)
            return {"simulated": False, **made}
        number = int(call.idempotency_key[:8], 16) % 9000 + 1000
        return {"simulated": True, **_SANDBOX[call.tool](call.arguments, number)}
