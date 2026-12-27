# DecisionVault — Copy-Ready Devpost Submission

Replace every `REPLACE_...` value before submitting.

## Project name

DecisionVault

## Tagline

An agent that remembers why your team decided—and catches contradictions across fresh sessions.

## Links

- **Code:** `REPLACE_WITH_PUBLIC_GITHUB_URL`
- **Live demo:** `REPLACE_WITH_DEPLOYED_DEMO_URL`
- **Video:** `REPLACE_WITH_YOUTUBE_OR_VIMEO_URL`

## Inspiration

Engineering teams make important architecture choices in chats, tickets, meetings, and pull requests. The final choice may be documented, but the reason and rejected alternatives are often lost. Later, a human or coding agent can unknowingly propose the same unsafe or incompatible option again.

We wanted to build memory that changes an agent’s behavior, not a chatbot that merely stores transcripts.

## What it does

DecisionVault is an architecture-decision memory agent. A user can record a durable project decision such as “Use OAuth 2.1 with PKCE; reject JWT-only authentication.” DecisionVault structures the decision, embeds it, and persists it in CockroachDB with its source, stance, status, confidence, and audit metadata.

The user can then open a completely fresh conversation and propose a contradictory change. DecisionVault searches active CockroachDB memory by semantic meaning, recalls the earlier choice, explains the conflict, and—when the user explicitly commits to a replacement—stores the new decision and marks the previous one superseded in the same transaction.

The result is an auditable decision lifecycle: active, recalled, contradicted, and superseded—not just chat history.

## The demo moment

1. Record an OAuth/PKCE decision.
2. Start a fresh conversation with no copied messages.
3. Propose JWT-only authentication using different wording.
4. Watch CockroachDB vector retrieval find the earlier decision.
5. See the agent flag the conflict.
6. See the old memory become `superseded` and the replacement become `active` atomically.
7. Use the Managed MCP inspector to verify the live database, tables, memory schema, and active/superseded counts.

## How we built it

The frontend is a zero-build HTML/CSS/JavaScript interface served by FastAPI. The backend implements a retrieve → plan → act → persist loop:

- Amazon Titan Text Embeddings V2 embeds the current message.
- CockroachDB performs workspace-scoped cosine vector search over active memory.
- Amazon Nova 2 Lite receives the current message, recent session context, and retrieved memory, then returns a typed JSON action plan.
- The backend validates and allowlists every referenced memory ID.
- A retryable CockroachDB transaction stores the response, optional new memory, supersession updates, and agent-run trace.
- AWS Lambda hosts the FastAPI application through Mangum, with API Gateway providing the public endpoint and X-Ray providing traces.

## CockroachDB tools used

### CockroachDB Distributed Vector Indexing

`memories.embedding` is a `VECTOR(256)` column containing normalized Amazon Titan embeddings. We created a distributed cosine vector index with `workspace_id` as a prefix:

```sql
VECTOR INDEX memory_embedding_idx (
  workspace_id,
  embedding vector_cosine_ops
)
```

Every agent turn embeds the current message and retrieves the nearest active memories only inside the authenticated workspace. This retrieval is production behavior: it changes the answer, conflict state, and database action. CockroachDB also holds the operational records and lifecycle state, so vector data and transactional truth cannot drift apart.

### CockroachDB Cloud Managed MCP Server

DecisionVault connects to `https://cockroachlabs.cloud/mcp` with a dedicated service-account API key and `mcp-cluster-id`. The app discovers the live tools and invokes a fixed read-only allowlist to list databases/tables, inspect the real `memories` schema, and count active versus superseded memory. User prompts are never converted into MCP SQL. This gives judges and operators an auditable, live inspection plane separate from the transactional application path.

## AWS services used

### Amazon Bedrock

- **Amazon Nova 2 Lite** plans the response and memory action.
- **Amazon Titan Text Embeddings V2** produces normalized 256-dimensional query and memory vectors.

### AWS Lambda and API Gateway

The FastAPI application is deployed as a Python 3.12 Lambda through AWS SAM and Mangum. API Gateway exposes the functional demo URL. The deployment enables AWS X-Ray and grants only the Bedrock model invocation actions needed by the configured models.

## Agentic Memory Design

CockroachDB stores conversation history, structured durable memory, embeddings, active/superseded state, provenance, retrieved-memory IDs, model plans, and run outcomes. Starting a fresh session proves that the answer does not depend on chat-window context. The recalled decision directly controls conflict detection and the subsequent state transition.

## Technical Implementation

The project uses a tenant-prefixed distributed vector index, typed Bedrock outputs, prompt-injection boundaries for retrieved memory, UUID allowlisting, bounded retrieval, full-transaction retries for CockroachDB serialization conflicts, and atomic supersession. Managed MCP uses Streamable HTTP and fixed read-only calls.

## Real-World Impact

DecisionVault can reduce architecture drift, repeated debates, security regressions, and lost rationale for engineering teams. The same pattern applies to incident-response decisions, compliance exceptions, product constraints, and autonomous agents that operate for months rather than one chat session.

## Production Readiness

The implementation includes hashed workspace tokens, tenant scoping on every data path, TLS database configuration, least-privilege SQL guidance, immutable history, failed-run records, request IDs, latency/model telemetry, health checks, security headers, CI, bounded connection pools, X-Ray tracing, and both serverless and Docker deployment paths.

## Creativity & Originality

Instead of replaying old messages, DecisionVault models memory evolution. It distinguishes active and superseded beliefs, detects semantic contradictions across empty sessions, and preserves the history of why an agent changed its mind.

## Challenges we ran into

The hardest part was making model-directed writes safe. A model can identify a retrieved record as `M1`, but it should never be able to fabricate an arbitrary UUID and update another workspace’s data. We solved this by resolving labels only against the current vector-search result and allowing supersession only for records that were both retrieved and marked as conflicts.

We also separated two concerns: the application uses transactional SQL for reliable memory mutations, while Managed MCP is deliberately constrained to a visible read-only audit path.

## Accomplishments we are proud of

- A fresh-session demo where durable memory visibly changes agent behavior.
- One database for semantic memory and transactional state.
- Atomic decision replacement without deleting history.
- A live Managed MCP inspector with no free-form SQL generation.
- A deployable, documented repository that can be reproduced from a clean clone.

## What we learned

Agent memory needs lifecycle and provenance, not just embeddings. A similarity match is useful only when the system also knows whether the record is active, where it came from, what replaced it, and which exact records influenced an action. CockroachDB made it practical to keep that semantic and transactional context together.

## What is next

- Team authentication through Amazon Cognito.
- Memory approval policies for high-impact changes.
- GitHub/Slack ingestion with source citations.
- Temporal and importance-aware reranking.
- Multi-region latency and failure demonstrations.
- Human-readable architecture-decision-record export.

## Built with

CockroachDB Cloud, CockroachDB Distributed Vector Indexing, CockroachDB Cloud Managed MCP Server, Amazon Bedrock, Amazon Nova 2 Lite, Amazon Titan Text Embeddings V2, AWS Lambda, Amazon API Gateway, AWS X-Ray, AWS SAM, FastAPI, Pydantic, psycopg, Mangum, HTML, CSS, and JavaScript.

## Feedback for CockroachDB

The single managed MCP endpoint, cluster-scoping header, tool discovery, and structured schema access made it possible to add a credible inspection path without deploying a custom proxy. For an even faster autonomous-agent integration, a versioned page containing the exact JSON input schema and one official Python API-key client example for every MCP tool would be especially useful.
