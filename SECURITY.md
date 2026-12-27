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
- no normal-flow delete permission in the example application role.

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
