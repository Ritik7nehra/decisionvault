# DecisionVault

**An agent that remembers why a software team made a decision, notices when a later conversation
or pull request contradicts it, and replaces it only after a person approves, keeping the history.**

Built with CockroachDB (memory, vector search and full-text search), Amazon Bedrock and FastAPI.

**[Try the live demo](https://lx0cli2ijk.execute-api.us-east-2.amazonaws.com/)**. No sign-up. It runs
on free trial credits, so it may be offline after January 2027.

![DecisionVault saves a decision, warns when a new session tries to reverse it, and replaces it only after approval](docs/demo.gif)

## What it does

1. In one session you record: *"Use OAuth 2.1 with PKCE; reject JWT-only authentication."*
2. Later, in a new session with no chat history, someone says: *"Switch to JWT-only and remove OAuth."*
3. The agent retrieves the earlier decision by meaning and flags the conflict.
4. The new decision is stored as `proposed`. Nothing changes until a person approves it.
5. On approval, the new decision becomes `active` and the old one is marked `superseded` and linked
   to it, in one transaction. On rejection, the old decision stays.

## The web app

- A three-step tour: record a decision, contradict it in a new chat, then decide.
- A conflict shows the current decision and the proposed change side by side.
- **Decisions** lists every record with its history, filters as you type and searches on Enter.
- **Trace** shows what the agent did and how close each memory was; **Insights** shows speed and cost.
- Light and dark colours, and a layout for phones.

Built with React and TypeScript in [`web/`](web/). Vite builds it into `app/static`, which the
Python app serves. Everything comes from the app's own address, so the Content-Security-Policy
allows no third-party or inline scripts.

## How it works

```mermaid
flowchart LR
    U[Browser UI] --> A[FastAPI agent]
    C[Coding assistant] -->|MCP| M[mcp_server.py]
    M -->|web API| A
    A -->|embed| T[Titan Text Embeddings V2]
    A -->|vector + word search| D[(CockroachDB)]
    A -->|message + memories| N[Nova 2 Lite]
    N -->|typed JSON plan| A
    A -->|one transaction| D
```

Design decisions worth a look:

| Decision | Why |
|---|---|
| Messages, memories, vectors and run traces share one database | No sync gap between a vector store and the source of truth |
| Vector index on `(workspace_id, status, embedding)` | CockroachDB accelerates filtered vector search only for index prefix columns |
| The model returns a typed plan; memory IDs are limited to those just retrieved | A model cannot rewrite records it was not shown |
| A change that replaces an active decision waits for approval | A wrong model answer cannot overwrite the record |
| A contradiction the user has not committed to is reported, not saved | A question or an idea never becomes a decision |
| Approval fails if the old decision has already been replaced | Two approvals cannot leave two active replacements |
| Retrieved memories are passed to the model as untrusted data | Reduces prompt injection through stored text |
| Chat turns are capped per workspace and per day | Bounds model spend on a public demo |

## Run it locally (no AWS account needed)

You need Python 3.12+, Node.js 22.18+ and CockroachDB, installed or through Docker:

```bash
docker run -d --name crdb -p 26257:26257 cockroachdb/cockroach:v26.4.1 start-single-node --insecure
```

Then:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
npm --prefix web ci
npm --prefix web run build    # builds the page into app/static
```

In `.env`, set:

```dotenv
DATABASE_URL=postgresql://root@localhost:26257/defaultdb?sslmode=disable
AI_MODE=deterministic
```

```bash
python scripts/migrate.py
uvicorn app.main:app --port 8000
```

Open <http://localhost:8000>.

To work on the page, keep that server running and start `npm --prefix web run dev`, which reloads
on every change and passes API calls to port 8000.

`deterministic` mode replaces the models with keyword rules so the app runs offline. It handles the
demo sentences but misreads questions and negations, so it says nothing about the real model's
accuracy.

## Check pull requests against decisions

[`examples/github/decisionvault-check.yml`](examples/github/decisionvault-check.yml) comments on a
pull request whose title or description contradicts a recorded decision. It needs a deployed
instance; setup steps are at the top of the file. The check writes no memory. The script also works
on its own:

```bash
DECISIONVAULT_URL=http://localhost:8000 \
DECISIONVAULT_WORKSPACE_ID=... DECISIONVAULT_WORKSPACE_TOKEN=... \
CHANGE_TITLE="Switch authentication to JWT and remove OAuth" \
python scripts/check_change.py
```

It compares the description of a change, not the code diff.

## Use it from your coding assistant (MCP)

[`scripts/mcp_server.py`](scripts/mcp_server.py) lets Claude Code, Cursor or another MCP client ask
"did we already decide this?" while you work. It runs on your machine and uses the web API, so it
needs no database or AWS credentials.

| Tool | What it does |
|---|---|
| `check_decision` | Says whether a planned change contradicts a recorded decision. Records no decision |
| `list_decisions` | Lists current decisions and changes waiting for approval |
| `record_decision` | Saves a decision. A change to an existing one is only proposed |

There is no approve tool: a person approves in the web app.

1. Install the dependency in a virtual environment: `pip install mcp==2.0.0`.
2. Open your DecisionVault app and create a workspace. In the browser's developer console, run
   `localStorage.getItem("decisionvault.workspace.v1")` to read its ID and token. With the same
   workspace, proposed changes appear in that browser with approve buttons (press ↻).
3. Add this to `.mcp.json` (Claude Code) or `.cursor/mcp.json` (Cursor), with full paths:

```json
{
  "mcpServers": {
    "decisionvault": {
      "command": "/path/to/decisionvault/.venv/bin/python",
      "args": ["/path/to/decisionvault/scripts/mcp_server.py"],
      "env": {
        "DECISIONVAULT_URL": "https://your-instance.example",
        "DECISIONVAULT_WORKSPACE_ID": "your-workspace-id",
        "DECISIONVAULT_WORKSPACE_TOKEN": "your-workspace-token"
      }
    }
  }
}
```

The token can also approve changes through the web API, so treat it like a password and keep that
file out of git. Each check or record counts toward the chat limits.

## How accurate is it?

[`evals/contradiction_cases.jsonl`](evals/contradiction_cases.jsonl) holds 60 labelled cases:
replacements, paraphrases, negations, questions, undecided proposals, restatements, compatible
additions and instructions planted in memory. They are synthetic and have not been reviewed by a
second person.

```bash
python scripts/evaluate.py                  # offline keyword rules, free
python scripts/evaluate.py --mode bedrock   # the real model, 60 paid calls
python scripts/evaluate.py --mode bedrock --cases evals/holdout_cases.jsonl   # 24 more
```

| Planner | 60 main cases | Wrong replacements | Replacement precision / recall | 24 later cases |
|---|---|---|---|---|
| Offline keyword rules (baseline) | 30 / 60 | 15 | 0.40 / 0.50 | 16 / 24 |
| Amazon Nova 2 Lite | 54 / 60 | 5 | 0.80 / 1.00 | 23 / 24 |

The score covers the planning step; retrieval is scored under [Search](#search). Each Nova 2 Lite figure is one run on
2026-12-27 (reports: [main](evals/nova-2-lite.json), [later](evals/nova-2-lite-holdout.json)).

The model's instructions were adjusted using the 60 main cases. The 24 in
[`holdout_cases.jsonl`](evals/holdout_cases.jsonl) were written before the last adjustment and not
used to tune it; the previous version passed 20 of them. One author wrote both sets, so expect
real messages to be harder.

It still sometimes offers a replacement nobody asked for (5 of the 40 main cases that contain no
change, 1 of the 16 later ones), when a message turns a change down or adds a rule. Nothing is
replaced without approval.

## Search

Records are found two ways: by **meaning** (Titan vectors, CockroachDB vector index) and by
**words** (CockroachDB full-text search). A short lookup of up to three words, such as `PKCE` or
`secrets manager`, merges the two rankings by reciprocal rank fusion. A longer question is ranked
by meaning alone, because mixing its everyday words in made the results worse.

| Method, on 50 held-back questions | Right decision first | In the top 5 |
|---|---|---|
| Meaning only | 76% | 90% |
| Words only | 56% | 62% |
| Always merged | 70% | 90% |
| **Merged for short lookups (the app)** | **84%** | **94%** |

The set is 50 made-up decisions and 100 questions, split by decision into a practice half and a
held-back half. The three-word rule was chosen on the practice half (70% first and 98% in the top
5, against 66% and 98% for meaning only), after the first merged version had already been scored on
both halves. One author wrote everything and nobody has reviewed it; one question is worth two
points. Meaning was ranked by exact cosine similarity, not through the approximate index.

```bash
export DATABASE_URL='postgresql://root@localhost:26257/defaultdb?sslmode=disable'  # disposable
python scripts/migrate.py
# the numbers above, from saved Titan rankings (free)
python scripts/evaluate_retrieval.py --embedder recorded:evals/retrieval/titan_rankings.json
python scripts/evaluate_retrieval.py --embedder bedrock   # ask Titan again, under one cent
```

## Speed and cost

Every chat turn records its total time, the time spent embedding, searching and in the model, and
the tokens Bedrock reports. Failed turns are recorded too, with what they had already spent. The
app shows the last 24 hours for your workspace, and `POST /api/usage` returns the same numbers for
up to 30 days (`hours`). Turns saved before measuring began are left out.

Cost is an estimate: recorded tokens times the prices in the configuration table. It leaves out
Lambda, API Gateway and the database.

Each turn also writes one JSON log line with these numbers and no message text. In CloudWatch Logs
Insights:

```
filter @message like /"event": "chat_turn"/
| parse @message '"latency_ms": *,' as latency
| stats count(), pct(latency, 50), pct(latency, 95) by bin(1h)
```

## Run with Amazon Bedrock

Set `AI_MODE=bedrock` and `DATABASE_URL` to your cluster, configure AWS credentials, then check
model access:

```bash
python scripts/verify_bedrock.py
```

Chat uses the US cross-Region inference profile `us.amazon.nova-2-lite-v1:0`, so the identity
needs `bedrock:InvokeModel` on the profile and on the model in each destination Region. See the
statements in [`template.yaml`](template.yaml).

## Deploy to AWS

`template.yaml` creates a Lambda function behind an API Gateway HTTP API. Migrate the cloud
database first, then:

```bash
make sam-build     # builds the page, then the function
sam deploy --guided
```

Keep secret parameter values out of any saved SAM configuration. When upgrading an existing
database, run `python scripts/migrate.py` again, before deploying the new code.

[`ops/least_privilege.sql`](ops/least_privilege.sql) sets up a database user without delete rights.

### Automatic releases

A push to `main` releases to the live demo once the tests pass. GitHub signs in to AWS with a
short-lived token, so no AWS key is stored. The new code is published as a numbered version,
applies the migrations and passes a health check before visitors reach it. If the public address
then fails, the previous version returns. Package versions are pinned in
[`requirements-lambda.txt`](requirements-lambda.txt), and the tests use the same ones.

Setting this up once is described in [`ops/github_deploy.md`](ops/github_deploy.md).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | none | CockroachDB connection string |
| `DATABASE_URL_S3` | none | Private `s3://bucket/key` holding that string, used if `DATABASE_URL` is empty |
| `AI_MODE` | `bedrock` | `bedrock` or `deterministic` |
| `BEDROCK_REGION` | `us-east-1` | Source Region for Bedrock |
| `BEDROCK_CHAT_MODEL_ID` | `us.amazon.nova-2-lite-v1:0` | Chat model or inference profile |
| `CHAT_LIMIT_PER_WORKSPACE_HOURLY` | `30` | Turns per workspace per hour |
| `CHAT_LIMIT_DAILY` | `500` | Turns across all workspaces per 24 hours |
| `PRICE_INPUT_PER_MILLION` | `0.33` | US dollars per million input tokens, for the cost estimate |
| `PRICE_OUTPUT_PER_MILLION` | `2.75` | US dollars per million output tokens |
| `PRICE_EMBEDDING_PER_MILLION` | `0.02` | US dollars per million embedding tokens |
| `MCP_INSPECTOR_ENABLED` | `false` | Exposes a read-only cluster inspector to every visitor |

The optional inspector uses CockroachDB Cloud Managed MCP and also needs `COCKROACH_MCP_API_KEY`
and `COCKROACH_CLUSTER_ID`. See [`.env.example`](.env.example) for the rest.

## Tests

```bash
ruff check .
pytest
npm --prefix web test     # the page's helpers and components
npm --prefix web run build   # type check, then build
```

The database tests are skipped unless you point them at a **disposable** CockroachDB:

```bash
TEST_DATABASE_URL='postgresql://root@localhost:26257/defaultdb?sslmode=disable' pytest
```

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/workspaces` | Create a workspace and return its token once |
| `POST` | `/api/conversations` | Start a new session |
| `POST` | `/api/chat` | Retrieve, plan, act, persist. `record_memory: false` only checks |
| `POST` | `/api/memories/list` | Active, proposed, superseded and rejected memories |
| `POST` | `/api/memories/search` | Find memories, old ones included, by meaning and words |
| `POST` | `/api/memories/resolve` | Approve or reject a proposed change |
| `POST` | `/api/usage` | Speed, tokens and estimated model cost for one workspace |
| `GET` | `/api/health?deep=true` | Application and database health |
| `GET` | `/api/config` | Non-secret settings for the UI |
| `GET` | `/api/mcp/inspect` | Cluster inspector, when enabled |

Interactive documentation is at `/docs`.

## Not done yet

- Amazon Nova 2 Lite sometimes offers a replacement when none was wanted.
- There are no user accounts. A workspace token lives in the browser, and whoever holds it can
  approve changes.
- Anyone can create a workspace, so one visitor can use up the daily cap for everyone.
- Search calls are not in the speed and cost numbers and have no daily cap of their own.

## Background

Started for the CockroachDB × AWS hackathon, *Build with Agentic Memory*. The submission material
is archived in [`docs/hackathon`](docs/hackathon).

## License

[MIT](LICENSE)
