"""The one real connector: Jira Cloud, one project, for one workspace.

Jira has no idempotency key, so each issue carries a label made from the call's key, and the label
is searched for before creating and after an interrupted call. Jira's search can lag a few seconds
behind a write, so this narrows the chance of a duplicate; it cannot rule it out.

Tested against a stand-in only. It has not been run against a real Jira site.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import boto3

TIMEOUT_SECONDS = 10
MAX_BYTES = 1_000_000
TOOLS = frozenset({"jira.search", "jira.create_issue"})


class JiraRefused(Exception):
    """Jira answered no, so nothing was changed."""


class JiraUnavailable(Exception):
    """Jira could not be reached or did not answer properly."""


class OutcomeUnknown(Exception):
    """A write that may or may not have happened. Repeating it blindly could do it twice."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def secret_from_aws(secret_id: str, region: str, client: Any = None) -> Callable[[], str]:
    """Read the token from AWS Secrets Manager when it is first needed, then keep it."""

    @lru_cache(maxsize=1)
    def read() -> str:
        try:
            source = client or boto3.client("secretsmanager", region_name=region)
            return source.get_secret_value(SecretId=secret_id)["SecretString"].strip()
        except Exception as exc:
            raise JiraUnavailable("The Jira token could not be read") from exc

    return read


def label_for(idempotency_key: str) -> str:
    return f"dv-{idempotency_key[:32]}"


def _document(text: str) -> dict[str, Any] | None:
    """Plain text as Atlassian Document Format, one paragraph to a line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in lines
        ],
    }


class Jira:
    def __init__(
        self,
        *,
        base_url: str,
        email: str,
        token: Callable[[], str],
        project: str,
        workspace_id: UUID,
        issue_type: str = "Task",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.token = token
        self.project = project
        self.workspace_id = workspace_id
        self.issue_type = issue_type

    def _request(
        self, method: str, path: str, *, query: dict | None = None, body: dict | None = None
    ) -> dict[str, Any]:
        credentials = base64.b64encode(f"{self.email}:{self.token()}".encode()).decode("ascii")
        request = urllib.request.Request(
            self.base_url + path + (f"?{urlencode(query)}" if query else ""),
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={
                "Authorization": f"Basic {credentials}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "DecisionVault",
            },
        )
        try:
            # Redirects are not followed, so the token is never passed to another address.
            with urllib.request.build_opener(_NoRedirect).open(
                request, timeout=TIMEOUT_SECONDS
            ) as response:
                return json.loads(response.read(MAX_BYTES))
        except urllib.error.HTTPError as exc:
            # Only the status is kept: an error body can repeat what was sent.
            refused = 400 <= exc.code < 500 and exc.code != 408
            raise (JiraRefused if refused else JiraUnavailable)(f"HTTP {exc.code}") from None
        except (OSError, ValueError) as exc:
            raise JiraUnavailable(exc.__class__.__name__) from None

    def _issue(self, key: str, **more: Any) -> dict[str, Any]:
        issue = {"key": key, **more}
        # A scoped token talks to api.atlassian.com, which has no page to browse to.
        if urlsplit(self.base_url).hostname != "api.atlassian.com":
            issue["url"] = f"{self.base_url}/browse/{key}"
        return issue

    def _matching(self, condition: str, limit: int) -> list[dict[str, Any]]:
        jql = f'project = "{self.project}"{condition} ORDER BY created DESC'
        found = self._request(
            "GET", "/rest/api/3/search/jql",
            query={"jql": jql, "maxResults": limit, "fields": "summary,status"},
        )
        return [
            self._issue(
                item["key"],
                summary=item["fields"].get("summary", ""),
                state=(item["fields"].get("status") or {}).get("name", ""),
            )
            for item in found.get("issues", [])
        ]

    def search(self, text: str) -> list[dict[str, Any]]:
        # Words only, so nothing in the text can change the shape of the query.
        words = " ".join(re.findall(r"\w+", text)[:12])
        return self._matching(f' AND text ~ "{words}"' if words else "", 5)

    def find(self, idempotency_key: str) -> dict[str, Any] | None:
        """The issue an earlier attempt made, if it made one."""
        found = self._matching(f' AND labels = "{label_for(idempotency_key)}"', 1)
        return {**found[0], "project": self.project} if found else None

    def create(self, arguments: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        if arguments["project"] != self.project:
            raise JiraRefused("That project is not allowed")
        earlier = self.find(idempotency_key)  # if this fails, nothing has been sent
        if earlier:
            return {**earlier, "found_existing": True}
        fields: dict[str, Any] = {
            "project": {"key": self.project},
            "issuetype": {"name": self.issue_type},
            "summary": " ".join(arguments["summary"].split()),
            "labels": [label_for(idempotency_key)],
        }
        if description := _document(arguments.get("description", "")):
            fields["description"] = description
        try:
            made = self._request("POST", "/rest/api/3/issue", body={"fields": fields})
            return self._issue(made["key"], project=self.project)
        except JiraRefused:
            raise
        except Exception as exc:
            raise OutcomeUnknown("The issue may or may not have been created") from exc
