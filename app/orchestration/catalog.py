"""The tools that exist, the roles that may use them, and what needs a person's approval.

All of it is code on the server. A planner, model or not, can only pick from these.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Risk = Literal["read", "draft", "write", "irreversible"]
# "read" and "draft" change nothing outside DecisionVault.
SIDE_EFFECTS: frozenset[str] = frozenset({"write", "irreversible"})

EMAIL_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PROJECT_KEY = r"^[A-Z][A-Z0-9]{1,9}$"


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchArguments(Arguments):
    query: str = Field(min_length=1, max_length=500)


class AccountArguments(Arguments):
    account: str = Field(min_length=1, max_length=120)


class AccountUpdateArguments(AccountArguments):
    field: Literal["owner", "stage", "next_step", "notes"]
    value: str = Field(min_length=1, max_length=500)


class BudgetArguments(Arguments):
    cost_center: str = Field(min_length=1, max_length=40)


class PurchaseArguments(Arguments):
    vendor: str = Field(min_length=1, max_length=120)
    amount_usd: float = Field(gt=0, le=1_000_000)
    description: str = Field(min_length=1, max_length=500)


class TestPlanArguments(Arguments):
    feature: str = Field(min_length=1, max_length=300)


class IssueArguments(Arguments):
    project: str = Field(pattern=PROJECT_KEY)
    summary: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)


class PageArguments(Arguments):
    space: str = Field(pattern=PROJECT_KEY)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class MessageArguments(Arguments):
    channel: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)


class EmailArguments(Arguments):
    to: list[str] = Field(min_length=1, max_length=5)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("to")
    @classmethod
    def addresses(cls, values: list[str]) -> list[str]:
        if not all(EMAIL_ADDRESS.fullmatch(value) for value in values):
            raise ValueError("every recipient must be one email address")
        return values


class HandoffArguments(Arguments):
    instructions: str = Field(min_length=1, max_length=2000)


@dataclass(frozen=True)
class Tool:
    name: str
    scope: str
    risk: Risk
    arguments: type[Arguments]
    summary: str
    # False only for what really happens: searching this workspace's own decisions, and
    # waiting for a person's agent to report back.
    simulated: bool = True

    @property
    def needs_approval(self) -> bool:
        return self.risk in SIDE_EFFECTS


@dataclass(frozen=True)
class Role:
    name: str
    summary: str
    tools: frozenset[str]
    # The kinds of recorded memory this role is shown.
    knowledge: frozenset[str]
    # The most sensitive data class it is shown.
    clearance: str


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool("memory.search", "memory:read", "read", SearchArguments,
             "Search this workspace's approved decisions", simulated=False),
        Tool("confluence.search", "confluence:read", "read", SearchArguments,
             "Search Confluence pages"),
        Tool("sharepoint.search", "sharepoint:read", "read", SearchArguments,
             "Search SharePoint files"),
        Tool("jira.search", "jira:read", "read", SearchArguments, "Search Jira issues"),
        Tool("crm.get_account", "crm:read", "read", AccountArguments, "Read a CRM account"),
        Tool("erp.get_budget", "erp:read", "read", BudgetArguments, "Read a budget"),
        Tool("qa.draft_test_plan", "qa:draft", "draft", TestPlanArguments,
             "Draft test cases inside DecisionVault"),
        Tool("agent.handoff", "agent:handoff", "write", HandoffArguments,
             "Hand work to a person's own agent", simulated=False),
        Tool("jira.create_issue", "jira:write", "write", IssueArguments, "Create a Jira issue"),
        Tool("confluence.publish_page", "confluence:write", "write", PageArguments,
             "Publish a Confluence page"),
        Tool("teams.post_message", "teams:post", "write", MessageArguments,
             "Post to a Teams channel"),
        Tool("email.send", "email:send", "irreversible", EmailArguments, "Send an email"),
        Tool("crm.update_account", "crm:write", "write", AccountUpdateArguments,
             "Change a CRM account"),
        Tool("erp.create_purchase_order", "erp:write", "irreversible", PurchaseArguments,
             "Create a purchase order"),
    )
}

_ALL_MEMORY = frozenset({"decision", "constraint", "preference", "fact", "task"})

ROLES: dict[str, Role] = {
    role.name: role
    for role in (
        Role("research", "Finds what is already known",
             frozenset({"memory.search", "confluence.search", "sharepoint.search"}),
             _ALL_MEMORY, "confidential"),
        Role("engineering", "Turns the goal into tracked work",
             frozenset({"memory.search", "jira.search", "jira.create_issue",
                        "confluence.publish_page", "agent.handoff"}),
             frozenset({"decision", "constraint", "fact", "task"}), "confidential"),
        Role("qa", "Plans how the work is checked",
             frozenset({"memory.search", "jira.search", "qa.draft_test_plan"}),
             frozenset({"decision", "constraint", "task"}), "internal"),
        Role("operations", "Tells people and handles business systems",
             frozenset({"memory.search", "teams.post_message", "email.send", "crm.get_account",
                        "crm.update_account", "erp.get_budget", "erp.create_purchase_order"}),
             frozenset({"decision", "constraint", "preference"}), "internal"),
    )
}

# Least privilege by default: everything here is simulated, and even so, spending money
# (erp:write) has to be switched on.
DEFAULT_SCOPES = ",".join(sorted({tool.scope for tool in TOOLS.values()} - {"erp:write"}))


@dataclass(frozen=True)
class Policy:
    """What this deployment allows, set by its owner through configuration."""

    scopes: frozenset[str]
    email_domains: frozenset[str]

    def violations(self, role: str, tool: str, arguments: dict) -> list[str]:
        found: list[str] = []
        if tool not in ROLES[role].tools:
            found.append(f"the {role} role may not use {tool}")
        if TOOLS[tool].scope not in self.scopes:
            found.append(f"the scope {TOOLS[tool].scope} is not granted")
        if tool == "email.send":
            outside = sorted(
                {address.rsplit("@", 1)[1].lower() for address in arguments["to"]}
                - self.email_domains
            )
            if outside:
                found.append(f"email to {', '.join(outside)} is not allowed")
        return found


def describe_catalog(policy: Policy, real: frozenset[str] = frozenset()) -> dict:
    """The routing rules, for people to inspect."""
    return {
        "roles": [
            {
                "name": role.name,
                "summary": role.summary,
                "tools": sorted(role.tools),
                "knowledge": sorted(role.knowledge),
                "clearance": role.clearance,
            }
            for role in ROLES.values()
        ],
        "tools": [
            {
                "name": tool.name,
                "summary": tool.summary,
                "risk": tool.risk,
                "scope": tool.scope,
                "granted": tool.scope in policy.scopes,
                "needs_approval": tool.needs_approval,
                "simulated": tool.simulated,
                # Real for the one workspace the deployment connected, simulated for the rest.
                "real_for_one_workspace": tool.name in real,
            }
            for tool in TOOLS.values()
        ],
    }
