"""The Jira connector against a stand-in Jira over real HTTP. No database needed."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fake_jira import EMAIL, TOKEN, FakeJira
from pydantic import ValidationError

from app.config import Settings
from app.orchestration.jira import (
    Jira,
    JiraRefused,
    JiraUnavailable,
    OutcomeUnknown,
    label_for,
    secret_from_aws,
)

KEY = "a" * 64
ISSUE = {"project": "KAN", "summary": "Fix the\nlogin bug", "description": "One.\n\nTwo."}


@pytest.fixture
def fake():
    with FakeJira() as server:
        yield server


def client(base_url: str, token: str = TOKEN) -> Jira:
    return Jira(base_url=base_url, email=EMAIL, token=lambda: token, project="KAN",
                workspace_id=uuid4())


def test_an_issue_is_created_with_a_label_and_one_paragraph_a_line(fake: FakeJira) -> None:
    made = client(fake.base_url).create(ISSUE, KEY)

    assert made == {"key": "KAN-1", "project": "KAN", "url": f"{fake.base_url}/browse/KAN-1"}
    [issue] = fake.issues
    assert issue["summary"] == "Fix the login bug"
    assert issue["labels"] == [label_for(KEY)] and issue["issuetype"] == "Task"
    paragraphs = [block["content"][0]["text"] for block in issue["description"]["content"]]
    assert paragraphs == ["One.", "Two."]


def test_the_same_call_does_not_create_a_second_issue(fake: FakeJira) -> None:
    jira = client(fake.base_url)
    jira.create(ISSUE, KEY)

    again = jira.create(ISSUE, KEY)

    assert again["key"] == "KAN-1" and again["found_existing"] and len(fake.issues) == 1


def test_a_refusal_means_nothing_happened(fake: FakeJira) -> None:
    fake.create_mode = "refuse"
    with pytest.raises(JiraRefused):
        client(fake.base_url).create(ISSUE, KEY)
    with pytest.raises(JiraRefused):
        client(fake.base_url, token="wrong").create(ISSUE, KEY)
    assert fake.issues == []


def test_a_lost_answer_is_unknown_and_the_issue_can_be_found(fake: FakeJira) -> None:
    fake.create_mode = "lose_answer"
    jira = client(fake.base_url)

    with pytest.raises(OutcomeUnknown):
        jira.create(ISSUE, KEY)

    assert jira.find(KEY)["key"] == "KAN-1"
    assert jira.find("b" * 64) is None


def test_another_project_is_refused_before_anything_is_sent(fake: FakeJira) -> None:
    with pytest.raises(JiraRefused):
        client(fake.base_url).create({**ISSUE, "project": "OTHER"}, KEY)
    assert fake.requests == []


def test_search_text_cannot_change_the_query(fake: FakeJira) -> None:
    jira = client(fake.base_url)
    jira.create(ISSUE, KEY)

    found = jira.search('login") OR project != "KAN')

    assert [issue["key"] for issue in found] == ["KAN-1"]
    last = fake.requests[-1][1]
    assert "%21%3D" not in last and last.count("project+%3D") == 1


def test_a_redirect_is_not_followed_so_the_token_stays_put(fake: FakeJira) -> None:
    with pytest.raises(JiraUnavailable):
        client(fake.base_url)._request("GET", "/redirect")
    assert fake.requests == [("GET", "/redirect")]


class Secrets:
    def __init__(self, value: str | None) -> None:
        self.value, self.reads = value, 0

    def get_secret_value(self, SecretId: str) -> dict[str, str]:  # noqa: N803  (boto3's name)
        self.reads += 1
        if self.value is None:
            raise RuntimeError(f"no access to {SecretId}")
        return {"SecretString": f"{self.value}\n"}


def test_the_token_can_come_from_secrets_manager_and_is_read_once() -> None:
    store = Secrets("from-the-vault")
    token = secret_from_aws("jira/token", "us-east-2", client=store)

    assert [token(), token()] == ["from-the-vault"] * 2 and store.reads == 1
    with pytest.raises(JiraUnavailable):
        secret_from_aws("jira/token", "us-east-2", client=Secrets(None))()


def jira_settings(**changes) -> Settings:
    values = {
        "jira_base_url": "https://team.atlassian.net", "jira_email": EMAIL,
        "jira_api_token": "shh-token", "jira_project": "KAN", "jira_workspace_id": uuid4(),
    }
    return Settings(_env_file=None, **(values | changes))


def test_jira_is_off_unless_every_part_is_set() -> None:
    assert Settings(_env_file=None).jira_base_url == ""
    assert "shh-token" not in repr(jira_settings())
    for missing in ("jira_email", "jira_api_token", "jira_project", "jira_workspace_id"):
        with pytest.raises(ValidationError):
            jira_settings(**{missing: None if missing == "jira_workspace_id" else ""})


@pytest.mark.parametrize(
    "change",
    [
        {"jira_base_url": "http://team.atlassian.net"},
        {"jira_base_url": "https://evil.example.com"},
        {"jira_base_url": "https://atlassian.net.evil.example.com"},
        {"jira_project": 'KAN" OR 1'},
    ],
)
def test_the_token_is_only_ever_sent_to_atlassian(change: dict) -> None:
    with pytest.raises(ValidationError):
        jira_settings(**change)
