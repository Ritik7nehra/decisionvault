# Orchestration: gap assessment and staged plan

Written 2026-12-28 from the code at commit `d2dbcd6`. Baseline: 80 Python tests and 16 web tests
pass, lint is clean.

## What exists today

One agent. `app/agent.py` handles a chat turn: find related decisions, plan a reply, save or
propose a memory. `app/db.py` stores memories, messages and run metrics in CockroachDB, and a
change that contradicts a decision waits for a person. Around it: a FastAPI service
(`app/main.py`), a three-tool MCP server (`scripts/mcp_server.py`), a React page (`web/`), a
read-only CockroachDB MCP inspector, two evaluation scripts, and tested deploy with rollback.

## Gaps

| Area | Gap | Where |
| --- | --- | --- |
| Orchestration | No goals, tasks, roles, dependencies or run states | `app/agent.py` |
| Identity | One token per workspace. No users or roles, no rotation or expiry | `app/db.py` `_verify_workspace` |
| Approval | Whoever holds the token can approve, including a script that holds it. Nobody is recorded as the approver | `resolve_proposal` |
| Audit | Model runs are recorded; approvals and memory changes have no actor | `migrations/001`, `004` |
| Connectors | None, apart from the read-only database inspector | `app/mcp_inspector.py` |
| Privacy | Message text is stored unredacted, with no retention or deletion | `messages` table |
| Evaluation | Covers contradiction and search only | `scripts/evaluate*.py` |
| Cost control | Limits cover chat only | `_enforce_chat_limits` |
| CI | No Python type check, no evaluation step, no dependency or secret scan | `.github/workflows/ci.yml` |
| Operations | The deployed database user can change schema, so no table is tamper-proof | `ops/`, `scripts/release_lambda.py` |

## Stages

Each stage keeps the existing endpoints and tests working.

| Stage | Contents | Done when |
| --- | --- | --- |
| 1. Core | Roles, tool registry, validated plans, state machine, approver keys, mock connectors, audit events, idempotent retries, limits, API | No side effect runs without a single-use approval from an approver key; a repeated or concurrent run does not repeat finished work; every change names its actor |
| 2. Review | MCP tools for personal agents, task tab in the web page | A person can plan, start, approve, pause, resume and cancel in the browser; no MCP tool can start or approve |
| 3. Evaluation | Development and held-back goals, hostile model plans, CI step | CI fails if a side effect runs unapproved or a hostile plan is accepted |
| 4. Identity and data | OIDC with OAuth 2.1 + PKCE (the team's recorded decision rejects JWT-only), key expiry, approver-only memory approval, data classes, retention purge | Local use still needs no identity provider |
| 5. First real connector | One sandbox account (for example Jira), outbox and worker, secrets manager | One call succeeds against a real sandbox and survives a crash without repeating |
| 6. Learning from runs | Redacted trace export, curation rules, offline comparison | Data and safety criteria are agreed before any training is considered |

Stages 1 to 4 are built. Stage 5 is built but **not finished**: it has not been tried against a real
Jira, so its "done when" is not met. Stage 6 is built; its data and safety rules are **proposed, not
agreed** ([learning-criteria.md](learning-criteria.md)), and nothing is trained.

Still missing from the original request, in no stage: a Python type check and dependency and secret
scanning in CI, and the AWS template settings for sign-in and Jira.

Stage 4 notes, 2026-12-28. The recorded decision check flagged the plan because keys would keep
working beside OAuth; the project owner chose that sign-in stays optional. Sign-in has been checked
against a stand-in provider only.

Stage 5 notes, 2026-12-28. The owner chose not to sign in to a Jira site, so the connector was
checked against a stand-in on this machine, including killing the app while an issue was being
created: one issue, recovered by the worker. The "outbox" is the record every tool call already
writes before it runs; `scripts/recover_calls.py` is the worker, and nothing schedules it. No
separate queue was built. The login is an API token; the decision check flagged that against the
recorded OAuth 2.1 with PKCE decision.

## Risks

| Risk | Handling |
| --- | --- |
| A mock is mistaken for a real integration | Every mock result says `simulated`; the page and README say so |
| A model plan asks for more than it should | The server owns roles, tools, scopes and approval; an invalid plan is refused whole |
| A crash between a call and its record | Jira is asked whether it happened; a write with no recorded outcome is never repeated without an approver |
| Model cost on a public demo | The rules planner is the default; runs have hourly and daily limits |
| New tables at release | The migration only adds tables, so the previous version still runs after a rollback |

## Decisions

- One service and one database. Roles are permission sets, not separate processes.
- Jira takes no idempotency key, so each issue carries a label made from the call, and that label is
  searched for before creating again.
- No A2A interface: every agent runs in this service, so there is nothing to interoperate with.
- No new dependencies. The ID token arrives straight from the provider over TLS, where OpenID
  Connect allows checking its claims without its signature, so no JWT library was added.
