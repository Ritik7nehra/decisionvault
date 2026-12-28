# Security Policy

## Supported version

The latest commit on the default branch is the supported version.

## Reporting a vulnerability

Use GitHub’s private security-advisory feature for the repository. Do not place credentials, exploit details, or private cluster information in a public issue.

## Demo threat model

DecisionVault is a demo application. It implements these controls:

- cryptographically random workspace tokens;
- SHA-256 token hashes at rest;
- workspace authentication and scoping on every application data query;
- TLS CockroachDB connection guidance;
- retrieved memory treated as untrusted data;
- model-returned memory IDs allowlisted against the current retrieval result;
- human approval before anything that contradicts an active decision takes effect;
- fixed read-only Managed MCP operations rather than user-generated SQL;
- the Managed MCP inspector endpoint is off by default, because it has no authentication;
- hourly per-workspace and daily overall caps on chat turns, plus API Gateway throttling;
- AI provider errors logged on the server and replaced with a generic message;
- bounded messages, retrieval counts, MCP limits, connection pools, and retries;
- security response headers;
- durable failed-run and completed-run telemetry;
- no normal-flow delete permission in the example application role;
- for orchestration: server-side role, tool and scope checks; a separate approver key; single-use
  approvals tied to the exact arguments; an audit trail the example role can only add to; redaction
  of common secret shapes. The limits of each are in the README.

## Member keys and sign-in

Operator, approver and viewer keys are random, stored only as SHA-256 hashes, shown once, can be
revoked and expire after 90 days by default. Give an assistant or script an operator key, never an
approver key, and set up the approver before sharing the workspace token: whoever sets up the first
one holds it.

Sign-in with an OpenID Connect provider is optional and uses the authorization code flow with PKCE.
The client secret, if any, belongs in a secrets manager. Ending a session takes effect at once.

## The Jira connection

Off unless configured, and limited to one workspace and one project. The API token is read from the
environment or AWS Secrets Manager, is never stored in the database or logged, is sent only to
`atlassian.net` or `api.atlassian.com` (or this machine, for testing), and is not sent on to a
redirect. Keep it in a secrets manager, give it the least access that works, and use a sandbox.

## Data handling

Decisions carry a data class that limits what task agents and member keys are shown. Old records are
removed only by `scripts/purge_retention.py`, run by an operator. Member email addresses are stored
for sign-in and can be cleared after revocation with `--revoked-days`.

`scripts/export_traces.py` writes past runs of named workspaces to a local file with private text
removed. Removal is by pattern and by field, so it can miss things; read a file before sharing it.
See [docs/learning-criteria.md](docs/learning-criteria.md).

## Secrets

Never commit:

- `.env`;
- CockroachDB connection strings or passwords;
- CockroachDB service-account API keys;
- AWS access keys or session tokens;
- generated SAM configurations containing secret parameter values.

For a longer-lived deployment, move the CockroachDB URL and MCP credential to AWS Secrets Manager, rotate the demo credentials after judging, and replace the browser-held workspace token with a managed identity system such as Amazon Cognito.

## Managed MCP

The application calls only `list_databases`, `list_tables`, `get_table_schema`, and a fixed aggregate `select_query`. It does not pass user prompts into MCP arguments. Use a dedicated service account scoped to a dedicated hackathon/staging cluster and rotate the key after the event.
