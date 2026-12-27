# DecisionVault

**An agent that remembers why a software team made a decision, recalls it in a fresh session, detects contradictions, and updates the durable record safely.**

DecisionVault is a submission for the **CockroachDB × AWS Hackathon — Build with Agentic Memory**. It uses CockroachDB as the operational system of record for conversations, agent state, semantic memories, embeddings, and decision supersession. Amazon Bedrock supplies the planning model and embeddings. CockroachDB Cloud Managed MCP provides a separate, read-only audit path that proves the application is connected to the live cluster.

> **Submission status:** the source bundle is complete. Before submitting, replace the three link placeholders below, add cloud credentials to `.env`, run the migration, deploy with AWS SAM, and record the demo.

## Submission links

| Deliverable | URL |
|---|---|
| Public source repository | `REPLACE_WITH_PUBLIC_GITHUB_URL` |
| Functional demo | `REPLACE_WITH_DEPLOYED_DEMO_URL` |
| Public video under 3 minutes | `REPLACE_WITH_YOUTUBE_OR_VIMEO_URL` |

## The idea in one minute

Teams make architecture decisions in chats, meetings, tickets, and pull requests. Months later, an assistant may suggest a choice that the team already rejected because the reason was buried in an old conversation.

DecisionVault turns those decisions into **durable, queryable agent memory**:

1. A user records a decision such as: “Use OAuth 2.1 with PKCE; reject JWT-only authentication.”
2. Amazon Titan Text Embeddings V2 converts the decision into a 256-dimensional vector.
3. CockroachDB stores the decision, embedding, source message, status, confidence, and transactional audit data.
4. The user opens a **fresh conversation** with no copied chat history.
5. The user proposes: “Switch to JWT-only and remove OAuth.”
6. CockroachDB Distributed Vector Indexing retrieves the earlier decision by semantic meaning.
7. Amazon Nova 2 Lite recognizes the contradiction and explains it.
8. When the user clearly commits to the new choice, DecisionVault stores the replacement and marks the prior memory `superseded` **in the same CockroachDB transaction**.

That fresh-session contradiction is the demo’s “wow” moment: memory is not decoration or a transcript archive; it directly changes the agent’s action.

## Why this is scoped for a short hackathon

The project deliberately focuses on one high-value workflow instead of a broad assistant:

- one polished decision-memory use case;
- one FastAPI service and static browser UI;
- one CockroachDB cluster;
- one Amazon Bedrock runtime client;
- one AWS SAM deployment;
- no separate vector database, queue, identity provider, or frontend build system.

The default stack can be configured and demonstrated in a few hours while still showing meaningful state, semantic retrieval, conflict handling, transactionality, security controls, observability, and a live second CockroachDB tool.

## Hackathon requirements satisfied

| Requirement | DecisionVault implementation |
|---|---|
| Agentic application with CockroachDB persistent memory | Conversations, messages, memories, embeddings, status transitions, and agent-run traces are stored in CockroachDB. Retrieved memory changes the answer and write action. |
| CockroachDB tool 1 | **Distributed Vector Indexing** performs tenant-prefixed cosine retrieval over active durable memories. |
| CockroachDB tool 2 | **CockroachDB Cloud Managed MCP Server** exposes a fixed read-only inspector for databases, tables, the live `memories` schema, and aggregate active/superseded counts. |
| AWS service | **Amazon Bedrock** runs Nova 2 Lite for planning and Titan Text Embeddings V2 for embeddings. The included deployment also runs the app on **AWS Lambda + API Gateway**. |
| Public open-source repository | Root `LICENSE` is MIT; source, migrations, scripts, tests, configuration example, and documentation are included. |
| Functional demo | Deploy with `sam build` and `sam deploy --guided`; the stack outputs `DemoUrl`. |
| Video under 3 minutes | See [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md). |

## Why this exact tool combination

The selected components minimize setup time while making both CockroachDB integrations visible and testable.

## CockroachDB tools used

### 1. CockroachDB Distributed Vector Indexing — core memory retrieval

This is the shortest path to a genuine memory system. Operational state and vectors remain in one transactional database, and the query can filter by workspace before ordering by cosine distance:

```sql
SELECT
    id,
    subject,
    content,
    1 - (embedding <=> $1::VECTOR(256)) AS similarity
FROM memories
WHERE workspace_id = $2
  AND status = 'active'
ORDER BY embedding <=> $1::VECTOR(256)
LIMIT 5;
```

The schema creates a prefix vector index:

```sql
VECTOR INDEX memory_embedding_idx (
    workspace_id,
    embedding vector_cosine_ops
)
```

The `workspace_id` prefix keeps retrieval isolated to one workspace, while `vector_cosine_ops` matches the normalized Titan embeddings and the `<=>` cosine-distance query.

### 2. CockroachDB Cloud Managed MCP Server — live audit plane

The application connects to `https://cockroachlabs.cloud/mcp` over Streamable HTTP using the official MCP Python SDK. The browser’s **Verify Managed MCP** button invokes only a fixed allowlist of read operations:

- `list_databases`
- `list_tables`
- `get_table_schema` for `public.memories`
- `select_query` with a hard-coded aggregate count by memory status

No user text is ever converted into MCP SQL. This provides visible evidence of the live CockroachDB integration without placing mutation authority in an unconstrained model-driven tool call.

## AWS services used

### 3. Amazon Bedrock — managed inference with minimal infrastructure

- **Amazon Nova 2 Lite** receives the current message, recent conversation context, and retrieved CockroachDB memories. It returns a validated JSON action plan.
- **Amazon Titan Text Embeddings V2** creates normalized 256-dimensional vectors for queries and durable memories.
- **AWS Lambda + API Gateway** host the FastAPI app through Mangum in the included SAM template.

This avoids training or hosting a model and keeps the implementation focused on agent behavior and memory design.

## Architecture

![DecisionVault architecture](docs/architecture.svg)

```mermaid
flowchart LR
    U[Browser UI] --> G[API Gateway]
    G --> L[FastAPI on AWS Lambda]
    L --> A[Decision agent loop]

    A -->|embed query| T[Bedrock Titan Text Embeddings V2]
    T -->|VECTOR 256| A
    A -->|workspace-filtered cosine search| V[CockroachDB Distributed Vector Index]
    V --> M[(CockroachDB memories)]
    M -->|retrieved active memories| A
    A -->|message + history + memories| N[Bedrock Nova 2 Lite]
    N -->|validated JSON plan| A
    A -->|atomic messages, memory, supersession, run trace| M

    L -->|fixed read-only calls| C[CockroachDB Cloud Managed MCP]
    C -->|database, tables, schema, counts| L
```

### Request flow

1. The API validates a workspace ID/token pair. Only a SHA-256 hash of the random token is stored in CockroachDB.
2. The user message is persisted before inference so the attempted turn is durable even when a model call fails.
3. Titan embeds the current message.
4. CockroachDB retrieves the top active memories for that workspace through the distributed cosine vector index.
5. Nova receives untrusted memory as data, not instructions, and produces a typed `AgentPlan`.
6. The server resolves model-returned labels such as `M1` only against IDs that were actually retrieved.
7. If a durable memory should be written, Titan embeds its self-contained content.
8. One retryable CockroachDB transaction writes the assistant response, new memory, any supersession updates, and the agent-run trace.
9. The UI displays the answer, semantic matches, write action, and complete memory ledger.

## Persistent memory schema

The migration is in [`migrations/001_init.sql`](migrations/001_init.sql). `EMBEDDING_DIMENSION` defaults to `256` and is rendered by [`scripts/migrate.py`](scripts/migrate.py).

### `workspaces`

| Column | Type | Purpose |
|---|---|---|
| `id` | `UUID` primary key | Tenant/workspace identity. |
| `name` | `VARCHAR(120)` | Human-readable demo name. |
| `access_token_hash` | `VARCHAR(64)` | SHA-256 hash of the browser-held workspace token. |
| `created_at` | `TIMESTAMPTZ` | Audit timestamp. |

### `conversations`

| Column | Type | Purpose |
|---|---|---|
| `id` | `UUID` primary key | A chat session. |
| `workspace_id` | `UUID` foreign key | Tenant isolation. |
| `label` | `VARCHAR(120)` | Optional session label. |
| `created_at` | `TIMESTAMPTZ` | Session timestamp. |

### `messages`

| Column | Type | Purpose |
|---|---|---|
| `id` | `UUID` primary key | Message identity. |
| `conversation_id` | `UUID` foreign key | Conversation ownership. |
| `role` | `user`, `assistant`, or `system` | Prompt role. |
| `content` | `TEXT` | Durable conversation history. |
| `metadata` | `JSONB` | Agent-run linkage and future metadata. |
| `created_at` | `TIMESTAMPTZ` | Ordered history. |

### `memories`

| Column | Type | Purpose |
|---|---|---|
| `id` | `UUID` primary key | Durable memory identity. |
| `workspace_id` | `UUID` foreign key | Required vector-index prefix and tenant scope. |
| `source_message_id` | `UUID` foreign key | Provenance back to the user message. |
| `memory_type` | enum-like `VARCHAR` | `decision`, `constraint`, `preference`, `fact`, or `task`. |
| `subject` | `VARCHAR(160)` | Stable topic such as `authentication`. |
| `content` | `TEXT` | Self-contained memory used in future sessions. |
| `stance` | `adopt`, `reject`, or `neutral` | Decision direction. |
| `status` | `active` or `superseded` | Memory lifecycle. Only active records are retrieved. |
| `importance` | `INT` 1–5 | Retrieval/explanation metadata. |
| `confidence` | `DECIMAL(5,4)` | Model confidence. |
| `embedding` | `VECTOR(256)` | Titan semantic representation. |
| `metadata` | `JSONB` | Rationale and conflict provenance. |
| `superseded_by_id` | self-referencing `UUID` | Links an old decision to its replacement. |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | Audit timestamps. |

Indexes include:

- `memory_embedding_idx (workspace_id, embedding vector_cosine_ops)` — distributed vector retrieval;
- `memories_workspace_timeline_idx` — ledger rendering;
- conversation/message timeline indexes — recent context;
- agent-run timeline index — operational traces.

### `agent_runs`

| Column | Type | Purpose |
|---|---|---|
| `id` | `UUID` primary key | One attempted agent turn. |
| `conversation_id` | `UUID` foreign key | Session linkage. |
| `input_message_id`, `output_message_id` | `UUID` foreign keys | Full input/output provenance. |
| `retrieved_memory_ids` | `UUID[]` | Exact records supplied to the model. |
| `plan` | `JSONB` | Validated action plan for debugging/audit. |
| `model_id`, `embedding_model_id` | `VARCHAR` | Model provenance. |
| `latency_ms` | `INT8` | Turn latency. |
| `status`, `error_code` | status fields | Completed or failed run telemetry. |
| `created_at` | `TIMESTAMPTZ` | Audit timestamp. |

## Agent behavior

The model returns this typed plan:

```json
{
  "assistant_response": "Conflict detected with M1 ...",
  "memory_action": {
    "store": true,
    "memory_type": "decision",
    "subject": "authentication",
    "content": "The project will use JWT-only authentication ...",
    "stance": "adopt",
    "importance": 4,
    "confidence": 0.91,
    "conflict_memory_ids": ["M1"],
    "supersedes_memory_ids": ["M1"],
    "rationale": "The user explicitly committed to replacing the prior decision."
  }
}
```

The backend does not trust those IDs directly. It maps labels to the exact rows returned by the vector query and discards unknown IDs. A memory can be superseded only when it was retrieved in the current turn and also identified as a conflict.

## Local setup

### Prerequisites

- Python 3.12+
- A CockroachDB Cloud cluster with vector indexing available
- An AWS account with Bedrock access in the selected region
- AWS credentials configured locally
- Optional for deployment: Docker, AWS CLI, and AWS SAM CLI

### 1. Clone and create the environment

```bash
git clone REPLACE_WITH_PUBLIC_GITHUB_URL
cd decisionvault
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
cp .env.example .env
```

On Windows PowerShell, activate with:

```powershell
.venv\Scripts\Activate.ps1
```

### 2. Configure CockroachDB SQL

In CockroachDB Cloud:

1. Create or select a hackathon cluster.
2. Choose **Connect** and create a SQL user.
3. Copy the PostgreSQL connection string with TLS enabled.
4. Put it in `.env`:

```dotenv
DATABASE_URL=postgresql://USERNAME:PASSWORD@HOST:26257/defaultdb?sslmode=verify-full
EMBEDDING_DIMENSION=256
```

For a smaller application-user blast radius, adapt and run [`ops/least_privilege.sql`](ops/least_privilege.sql) after the schema is created.

Run the migration:

```bash
python scripts/migrate.py
```

The script attempts to enable the vector-index cluster setting. It continues when the setting is already enabled or the current SQL user cannot change cluster settings. It then prints the indexes found on `memories`.

> Keep `EMBEDDING_DIMENSION=256` after migration. Changing it requires a new vector column/index migration and re-embedding existing memory.

### 3. Configure Amazon Bedrock

Set the region and model IDs in `.env`:

```dotenv
AI_MODE=bedrock
BEDROCK_REGION=us-east-1
BEDROCK_CHAT_MODEL_ID=amazon.nova-2-lite-v1:0
BEDROCK_EMBEDDING_MODEL_ID=amazon.titan-embed-text-v2:0
```

Confirm your AWS identity:

```bash
aws sts get-caller-identity
```

The principal running the app needs `bedrock:InvokeModel` for both configured models. Verify both inference paths before starting the UI:

```bash
python scripts/verify_bedrock.py
```

Expected output includes:

```text
Embedding dimensions: 256
Chat model: amazon.nova-2-lite-v1:0
```

### 4. Configure CockroachDB Cloud Managed MCP

In CockroachDB Cloud:

1. Open the target cluster and copy its cluster ID from the console URL.
2. Create a dedicated service account and API key.
3. Assign only the Cloud role needed for this hackathon cluster.
4. Use a staging/hackathon cluster, not unrelated production data.
5. Put the values in `.env`:

```dotenv
COCKROACH_MCP_URL=https://cockroachlabs.cloud/mcp
COCKROACH_CLUSTER_ID=YOUR_CLUSTER_UUID
COCKROACH_MCP_API_KEY=YOUR_SERVICE_ACCOUNT_API_KEY
COCKROACH_DATABASE=defaultdb
MCP_INSPECTOR_ENABLED=true
```

Verify the connection:

```bash
python scripts/verify_mcp.py
```

The result should list Managed MCP tools and return the live `memories` schema. A client configuration example is included in [`mcp-config.example.json`](mcp-config.example.json).

### 5. Run the application

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000`.

You can also use:

```bash
make run
```

### 6. Run the test suite

```bash
ruff check .
pytest --cov=app --cov-report=term-missing
```

### 7. Run an end-to-end smoke test

With the application running:

```bash
BASE_URL=http://localhost:8000 python scripts/smoke_test.py
```

The script creates an isolated workspace, stores the OAuth decision, starts a second turn without prior conversation context, submits a JWT-only replacement, and prints the conflict and memory ledger.

## Fast demo flow

1. Open the app and create `Hackathon Demo` workspace.
2. Click **1. Record OAuth decision**, then send it.
3. Point out the new active row in **Durable memory ledger**.
4. Click **2. Propose JWT switch**. This creates a fresh conversation before filling the contradictory message.
5. Send the message.
6. Point out:
   - the conflict warning;
   - the old decision retrieved as `M1` by semantic similarity;
   - the old row now marked `superseded`;
   - the replacement row marked `active`;
   - the trace stating both changes happened in the same transaction.
7. Click **Verify Managed MCP** and show the live tools, schema, and active/superseded counts.

## Publish the public GitHub repository

From the project directory, create the public repository after all local validation passes:

```bash
git init
git add .
git commit -m "Initial DecisionVault hackathon submission"
gh repo create decisionvault --public --source=. --remote=origin --push
```

Then configure the GitHub repository page:

1. In **About**, add a one-line description such as “Agentic architecture-decision memory powered by CockroachDB and Amazon Bedrock.”
2. Add the deployed `DemoUrl` as the website.
3. Confirm GitHub detects the root [`LICENSE`](LICENSE) as MIT.
4. Add topics such as `cockroachdb`, `aws`, `amazon-bedrock`, `agentic-ai`, `vector-search`, and `hackathon`.
5. Replace `REPLACE_WITH_PUBLIC_GITHUB_URL` in this README with the public URL and push the update.

The GitHub CLI command requires an authenticated `gh` session. The equivalent flow through the GitHub website is also valid; do not commit `.env`, generated SAM secret parameters, or cloud credentials.

## AWS deployment with SAM

The included [`template.yaml`](template.yaml) creates:

- an AWS Lambda function using Python 3.12;
- an Amazon API Gateway HTTP API;
- X-Ray active tracing;
- least-scope model invocation statements for the configured Bedrock model IDs;
- environment configuration for CockroachDB, Bedrock, and Managed MCP.

### 1. Migrate the cloud database first

Run from your local machine with the production/demo `DATABASE_URL`:

```bash
python scripts/migrate.py
```

### 2. Build

```bash
sam validate --lint
sam build --use-container
```

### 3. Deploy

```bash
sam deploy --guided
```

Suggested guided answers:

```text
Stack Name: decisionvault
AWS Region: us-east-1
Parameter DatabaseUrl: <CockroachDB URL>
Parameter CockroachMcpApiKey: <service-account key>
Parameter CockroachClusterId: <cluster UUID>
Parameter CockroachDatabase: defaultdb
Parameter BedrockChatModelId: amazon.nova-2-lite-v1:0
Parameter BedrockEmbeddingModelId: amazon.titan-embed-text-v2:0
Parameter AwsRegionForBedrock: us-east-1
Confirm changes before deploy: Y
Allow SAM CLI IAM role creation: Y
Disable rollback: N
Save arguments to configuration file: Y
```

CloudFormation treats the database URL and MCP API key parameters as `NoEcho`. Never commit a generated SAM configuration containing secret parameter values.

After deployment, copy the `DemoUrl` stack output and run:

```bash
BASE_URL=https://YOUR_API_ID.execute-api.us-east-1.amazonaws.com \
  python scripts/smoke_test.py
```

Then test the URL in an incognito browser before adding it to Devpost.

## Docker option

The Dockerfile is useful for local parity or a later ECS deployment:

```bash
docker build -t decisionvault .
docker run --rm -p 8000:8000 --env-file .env decisionvault
```

The submitted AWS path is Bedrock plus Lambda/API Gateway; ECS is not required.

## API surface

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/config` | Non-secret stack configuration for status pills. |
| `GET` | `/api/health?deep=true` | Application and optional live database health. |
| `POST` | `/api/workspaces` | Creates a workspace and returns its one-time random token. |
| `POST` | `/api/conversations` | Starts a fresh session without clearing durable memory. |
| `POST` | `/api/chat` | Runs retrieve → plan → act → persist. |
| `POST` | `/api/memories/list` | Returns the workspace’s active and superseded ledger. |
| `GET` | `/api/mcp/inspect` | Runs the fixed read-only Managed MCP verification. |

Interactive OpenAPI documentation is available at `/docs`; the browser UI is the intended judging surface.

## Production-readiness decisions

### Security

- Workspace tokens are generated with a cryptographically secure random generator.
- Only SHA-256 token hashes are stored in CockroachDB; plaintext tokens remain in the current browser’s local storage.
- Every workspace data query revalidates the token and includes `workspace_id` scoping.
- Retrieved memories are explicitly treated as untrusted data in the model prompt to reduce memory-based prompt injection.
- Model-returned memory IDs are allowlisted against the current retrieval result.
- Managed MCP receives only fixed read-only calls; user text cannot become MCP SQL.
- `.env`, virtual environments, SAM build output, and common secret files are ignored by Git.
- Security headers include CSP, frame denial, no-sniff, referrer policy, and HSTS on HTTPS.
- [`ops/least_privilege.sql`](ops/least_privilege.sql) demonstrates a SQL user without delete privileges.

For a production rollout, replace the browser-token demo identity with a managed identity provider and store SQL/MCP credentials in AWS Secrets Manager rather than Lambda environment variables.

### Reliability and consistency

- CockroachDB serialization failures are retried with bounded exponential backoff around the **entire transaction**.
- A replacement memory and all superseded records update atomically.
- User messages are persisted before model inference, and failed agent runs are recorded when possible.
- Active memory is never deleted during the normal flow; decision history remains auditable.
- CockroachDB stores operational data and vectors together, preventing consistency gaps between a separate vector database and the source of truth.

### Observability

- Every HTTP response receives an `X-Request-ID`.
- Structured server logs include request ID, method, path, and latency.
- `agent_runs` stores retrieved IDs, validated plan, model IDs, status, error code, and latency.
- The SAM function enables AWS X-Ray active tracing.
- Managed MCP verification exposes connection errors without returning the API key.

### Scalability

- The vector index has `workspace_id` as a prefix column, avoiding cross-tenant nearest-neighbor searches.
- Stateless FastAPI/Lambda instances can scale horizontally because session and memory state live in CockroachDB.
- Connection-pool size is bounded and configurable for serverless concurrency.
- Memory retrieval is capped by `MEMORY_TOP_K` and MCP results are bounded by fixed limits.

## Judging criteria mapping

### Agentic Memory Design

CockroachDB is the behavior-changing memory system, not a logging sidecar. DecisionVault persists source conversations, structured memory, embeddings, lifecycle state, provenance, and execution traces. A new conversation retrieves old active decisions semantically; that memory causes the agent to flag a contradiction and can trigger an atomic supersession action.

### Technical Implementation

The core retrieval query uses a distributed cosine vector index with a tenant prefix. Bedrock output is parsed into Pydantic types, returned labels are resolved to known UUIDs, and all related writes use retryable transactions. Managed MCP uses the official Streamable HTTP client and an explicit read-only tool allowlist for live schema and count verification.

### Real-World Impact

Architecture drift creates security issues, duplicate work, and inconsistent implementations. A durable decision agent can help engineering teams, incident responders, compliance teams, and long-running autonomous coding agents preserve both the decision and its rationale across sessions and personnel changes.

### Production Readiness

The design includes tenant isolation, hashed access tokens, least-privilege SQL guidance, prompt-injection boundaries, ID allowlisting, bounded input/retrieval, transaction retries, immutable history, run traces, request IDs, security headers, X-Ray, health checks, CI, and container/serverless deployment options.

### Creativity & Originality

Most memory demos replay chat history. DecisionVault models **decision lifecycle**: active decisions, semantic contradiction detection, explicit replacement, transactional supersession, and auditability. Its memorable demo intentionally removes conversation context before proving that durable database memory still changes the agent’s behavior.

## Repository structure

```text
.
├── app/
│   ├── agent.py              # Retrieve-plan-act-persist orchestration
│   ├── ai.py                 # Bedrock and deterministic test adapters
│   ├── config.py             # Typed environment configuration
│   ├── db.py                 # CockroachDB repository and transaction retries
│   ├── main.py               # FastAPI routes and Lambda handler
│   ├── mcp_inspector.py      # Fixed read-only Managed MCP client
│   ├── models.py             # API and agent plan types
│   └── static/               # Zero-build browser UI
├── migrations/001_init.sql   # CockroachDB schema and distributed vector index
├── ops/least_privilege.sql   # Example reduced SQL grants
├── scripts/
│   ├── migrate.py
│   ├── smoke_test.py
│   ├── verify_bedrock.py
│   └── verify_mcp.py
├── tests/                    # Agent parsing and artifact checks
├── docs/architecture.svg
├── template.yaml             # Lambda + API Gateway + Bedrock IAM
├── Dockerfile
├── VIDEO_SCRIPT.md
├── SUBMISSION_CHECKLIST.md
├── DEVPOST_SUBMISSION.md
├── VALIDATION_REPORT.md
└── LICENSE
```

## Local deterministic mode

For UI work without consuming Bedrock calls:

```dotenv
AI_MODE=deterministic
```

This mode uses a reproducible hash embedding and rule-based planner. It still exercises CockroachDB writes and vector retrieval, but **do not use it in the submitted video**. The top status bar visibly warns when Bedrock is not active.

## Troubleshooting

### `DATABASE_URL is not configured`

Copy `.env.example` to `.env`, replace the placeholder URL, and restart the app.

### Vector index migration fails

- Confirm the cluster supports vector indexes.
- Confirm `EMBEDDING_DIMENSION` is one of Titan V2’s supported dimensions; this project uses `256`.
- Try the schema with an administrative SQL user, then switch the app to the least-privilege user.
- If changing the cluster setting is denied, it may already be enabled; inspect the later migration error rather than the setting warning.

### Bedrock returns `AccessDeniedException`

- Confirm the AWS identity with `aws sts get-caller-identity`.
- Confirm `BEDROCK_REGION` matches a region where the configured models are available.
- Grant `bedrock:InvokeModel` for the model ARNs.
- Run `python scripts/verify_bedrock.py` before debugging the web app.

### Managed MCP is not configured

Set both `COCKROACH_MCP_API_KEY` and `COCKROACH_CLUSTER_ID`. Confirm the service account has access to the selected cluster and that the cluster ID is the UUID from the Cloud Console URL.

### Managed MCP lists tools but a call fails

The endpoint may evolve its input schema. `mcp_inspector.py` discovers each tool’s input properties and maps common aliases. The UI returns the individual call error while retaining the successful tool list so it is easy to adjust one alias without affecting the agent’s core memory loop.

### Lambda times out connecting to CockroachDB

- Verify the SQL endpoint is publicly reachable or configure the required networking path.
- Keep TLS in the connection string.
- Reduce `DB_POOL_MAX_SIZE` for high Lambda concurrency.
- Check Lambda logs and the `/api/health?deep=true` endpoint.

## Submission assets

- Copy-ready Devpost text: [`DEVPOST_SUBMISSION.md`](DEVPOST_SUBMISSION.md)
- Narrated shot list under three minutes: [`VIDEO_SCRIPT.md`](VIDEO_SCRIPT.md)
- Line-by-line final checks: [`SUBMISSION_CHECKLIST.md`](SUBMISSION_CHECKLIST.md)
- Local validation results and credential-dependent checks: [`VALIDATION_REPORT.md`](VALIDATION_REPORT.md)
- Architecture diagram source: [`docs/architecture.dot`](docs/architecture.dot)
- Architecture diagram image: [`docs/architecture.svg`](docs/architecture.svg)

## Official references

- CockroachDB vector indexes: <https://www.cockroachlabs.com/docs/stable/vector-indexes>
- CockroachDB Cloud Managed MCP: <https://www.cockroachlabs.com/docs/cockroachcloud/connect-to-the-cockroachdb-cloud-mcp-server>
- MCP Python SDK: <https://github.com/modelcontextprotocol/python-sdk>
- Amazon Bedrock Converse API: <https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference-call.html>
- Amazon Nova 2 Lite: <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-lite.html>
- Amazon Titan Text Embeddings V2: <https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html>
- AWS SAM: <https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/what-is-sam.html>

## License

Released under the [MIT License](LICENSE).
