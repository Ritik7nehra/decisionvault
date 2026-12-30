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

## Agents that act, only with approval

> In the live demo, under the **Tasks** tab. Its connectors are **simulated**: nothing outside the app is
> changed. Sign-in and Jira are not set up there.

Give it a goal. A department agent breaks it into tasks for four agent roles, checks it against the
team's approved decisions, runs what only reads, and stops at anything that would change something
until an approver says yes. Every step is recorded.

```mermaid
flowchart LR
    G[Goal] --> P[Planner<br/>rules, or Bedrock]
    M[(Approved decisions)] --> P
    P --> V{Server check<br/>role, tool, arguments, scope}
    V -->|outside the rules| X[Refused and recorded]
    V --> T[Tasks and dependencies]
    T -->|read or draft| C[Connectors<br/>simulated, or real Jira]
    T -->|changes something| A{Approver key}
    A -->|approve| C
    A -->|reject| S[Dependents skipped]
    T -->|handoff| H[A person's agent, over MCP]
    C --> L[(Audit trail)]
```

### Try it locally

1. Start the app as in [Run it locally](#run-it-locally-no-aws-account-needed) (no AWS needed) and
   create a workspace.
2. Open **Tasks**, type *Fix the login bug and tell the team*, press **Make plan**, then **Start**.
3. Press **Set up approver key**, then approve or reject each action. You see the exact values first.
4. For the handed-off task, report it from your coding assistant over MCP, or press
   **Mark done by hand**.

### An example run

From a local instance on 2026-12-28. The approver rejected the Teams message.

```text
status: partial
t1  research     memory.search        succeeded
t2  engineering  jira.create_issue    succeeded  approval
t3  engineering  agent.handoff        succeeded  approval
t4  qa           qa.draft_test_plan   succeeded
t5  operations   teams.post_message   rejected   approval

owner                run_created
agent:research       task_assigned        t1
   ...               (t2 to t5 assigned)
owner                run_started
agent:research       tool_call_started    t1
agent:research       tool_call_succeeded  t1
agent:engineering    approval_requested   t2
system               run_waiting
approver:Priya       approval_granted     t2
agent:engineering    tool_call_started    t2
agent:engineering    tool_call_succeeded  t2
agent:engineering    approval_requested   t3
agent:qa             tool_call_started    t4
agent:qa             tool_call_succeeded  t4
approver:Priya       approval_granted     t3
agent:engineering    task_handed_off      t3
owner                handoff_reported     t3
agent:operations     approval_requested   t5
approver:Priya       approval_rejected    t5
system               run_partial
```

### Roles and tools

| Role | May use | Sees these kinds of memory |
|---|---|---|
| research | decision search, Confluence and SharePoint search | all |
| engineering | decision search, Jira, Confluence publishing, handoff | decisions, constraints, facts, tasks |
| qa | decision search, Jira search, test-case drafting | decisions, constraints, tasks |
| operations | decision search, Teams, email, CRM, ERP | decisions, constraints, preferences |

The roles are permission sets inside one service, not separate processes. `GET
/api/orchestrations/catalog` shows each tool's risk, scope and whether it needs approval.

### What is real and what is simulated

| Piece | State |
|---|---|
| Decision search, plans, approvals, run history, audit trail | **Real**, stored in CockroachDB |
| Sign-in with OpenID Connect | Written and tested with a stand-in; **never run against a real provider** |
| Handoff to a person's agent over MCP | **Real**; the report is that agent's claim and is not verified |
| Jira search and issue creation | **Simulated** unless you [connect Jira](#connect-jira-optional). Tested with a stand-in; **never run against a real Jira** |
| Email, Teams, Confluence, SharePoint, ERP, CRM | **Simulated.** No network call is made; results say `simulated` |
| Test-case drafting | **Simulated** from a fixed template |
| Rules planner | **Real**, keyword rules; the default |
| [Learning from past runs](#learning-from-past-runs) | Export, rules and comparison work; tried on made-up runs. **No model training** |
| Bedrock planner (`ORCHESTRATION_PLANNER=model`) | Written and tested with a stand-in; **never run against a real model** |

No A2A interface is offered: all agents run in one service, so there is nothing to interoperate with.

### Security model

- **The server decides.** Roles, tools, scopes and what needs approval are code and configuration.
  A plan is data: an unknown tool, a tool outside the role, or an extra field such as
  `"needs_approval": false` refuses the whole plan.
- **Separate keys.** The workspace key can plan and start but not approve. An approver key can
  approve but not ask for work. After the first approver, only an approver can add another.
- **Changing decisions needs the approver too.** Once a workspace has an approver, approving,
  rejecting or reclassifying a decision is refused to the workspace key.
- **Keys expire** after 90 days (`MEMBER_KEY_DAYS`) and can be revoked. An expired approver key does
  not hand approval back to the workspace key.
- **An approval is for one action, once.** It is tied to the tool and its exact arguments, used up by
  one call, and lost when the plan is revised.
- **No silent repeats.** A finished action is not done twice in a run. A write with no recorded
  outcome is retried only after an approver says to.
- **Untrusted text.** Connector results and handoff reports are stored and shown, never fed to the
  planner.
- **Redaction.** Common secret shapes are removed from goals, plans and results; the audit trail also
  hides email addresses. Pattern matching misses things.
- **Limits.** Plans are capped per workspace per hour and across all workspaces per day.

What this does **not** do, and would need organisational review before real use: the workspace key
does not expire and still reads everything; the first approver is whoever sets one up first; data is
not encrypted by the app itself; a database administrator can change the audit trail; and nothing is
deleted unless someone runs the purge. It is not certified for SOX or anything else.

### Sign-in (optional)

With no provider configured nothing changes, so local development needs none. To let people sign in
with an OpenID Connect provider (OAuth 2.1 authorization code flow with PKCE):

1. Register an app at the provider with the redirect address
   `https://your-instance.example/api/auth/callback`.
2. Set `OIDC_ISSUER`, `OIDC_CLIENT_ID` and `OIDC_REDIRECT_URI`, plus `OIDC_CLIENT_SECRET` if the
   provider insists on one. Keep the secret in a secrets manager, not in the repository.
3. Invite people by email address. The workspace owner can invite the first approver. Type it
   carefully: only an approver can remove an approver.

```bash
curl -X POST https://your-instance.example/api/members -H 'Content-Type: application/json' \
  -d '{"workspace_id":"…","workspace_token":"…","name":"Jane","role":"approver","email":"jane@example.com"}'
```

4. In **Tasks**, they open **Approver access** and press **Sign in**.

The provider only says who someone is. DecisionVault gives them a random session key, stored as a
hash, that lasts 8 hours (`SESSION_HOURS`) and ends on sign-out or revocation. No JWT is used as a
session. The provider must report the email as verified, and the first account to sign in with an
address stays tied to it.

Two honest limits. It has been tested with a stand-in provider only, **not with a real one**. And the
web page still needs the workspace key to open a workspace, so sign-in adds approval rights to a
browser that already has it.

### Data classes

Every decision is `public`, `internal` (the default), `confidential` or `restricted`; change it on
its card under **Decisions**. A replacement keeps the higher class of what it replaces.

| Class | Given to task agents | Shown in a run to |
|---|---|---|
| public, internal | all roles | every key |
| confidential | research and engineering | workspace, approver, operator |
| restricted | none, and not to the planner | workspace, approver |

This limits agents and member keys. The chat agent and anyone with the workspace key still read
everything. A plan written by the model planner could quote a confidential decision in a task.

### Deleting old data

```bash
python scripts/purge_retention.py --runs-days 90 --chat-days 90 --audit-days 365          # counts only
python scripts/purge_retention.py --runs-days 90 --chat-days 90 --audit-days 365 --apply
```

It removes finished runs, idle conversations, old audit events and, with `--revoked-days`, the email
addresses of revoked members. It never removes decisions. Run it as an operator: the application's
own database user cannot delete. Nothing schedules it for you. If every approver key is lost,
`python scripts/reset_approvers.py --workspace <id> --apply` lets the owner set up a new one.

### Connect Jira (optional)

Off by default. With these set, **one workspace** searches and creates issues in **one project** of a
real Jira Cloud site. Every other workspace keeps the stand-in, so a visitor to a shared instance
cannot reach your Jira.

| Setting | Meaning |
|---|---|
| `JIRA_BASE_URL` | `https://your-site.atlassian.net`, or `https://api.atlassian.com/ex/jira/<cloudId>` for a scoped token |
| `JIRA_EMAIL` | The account the token belongs to |
| `JIRA_API_TOKEN` | The token. Or `JIRA_API_TOKEN_SECRET`, the name of an AWS Secrets Manager secret |
| `JIRA_PROJECT` | The only project it may touch, for example `KAN` |
| `JIRA_WORKSPACE_ID` | The only workspace that reaches Jira |
| `JIRA_ISSUE_TYPE` | `Task` unless you set it |

Use a sandbox site, not a company one, and set up the workspace's approver first. The workspace id
is in the reply to `POST /api/workspaces`, or in the browser console:
`JSON.parse(localStorage['decisionvault.workspace.v1']).workspaceId`.

The login is an Atlassian API token, which expires within a year and can be revoked. That is not the
team's recorded "OAuth 2.1 with PKCE" decision: Atlassian's OAuth guide asks for a client secret and
does not mention PKCE.

**If a call is interrupted.** Every call is recorded before it is made. If the app stops, or Jira's
answer is lost, the step says the call may have happened. **Continue**, **Retry** or
`python scripts/recover_calls.py` then looks the issue up by a label made from the call, and records
it without creating anything. Nothing schedules that script. Jira's search can lag a few seconds, so
only an approver may send the call again, after looking in Jira.

Not tried: a real Jira site, or a real AWS secret. The AWS template does not pass these settings, so
the live demo has no Jira connection. Approving an issue sends its text to Jira, so read it first.

### Learning from past runs

Three commands turn finished runs into data for judging a planner. Nothing is trained, and nothing
leaves your machine.

```bash
python scripts/export_traces.py --workspace <id> --out traces/traces.jsonl   # private text removed
python scripts/curate_traces.py traces/traces.jsonl --out traces/dataset     # examples and counter-examples
python scripts/compare_planners.py traces/dataset                            # rules planner, free
```

`compare_planners.py` can also score plans made elsewhere (`--plans`) or ask Bedrock
(`--planner model`, which costs money and has not been run). The rules for what is kept, and what a
new planner must show, are in [docs/learning-criteria.md](docs/learning-criteria.md). They are
**proposed, not agreed**.

Tried only on runs made up for testing: 7 runs gave 4 examples and 1 counter-example, and no
set-aside examples, so the comparison gave no verdict. It did show that the rules planner asks again
for an action a person had rejected: it does not learn from "no".

### How it was evaluated

```bash
TEST_DATABASE_URL='postgresql://root@localhost:26257/defaultdb?sslmode=disable' \
  python scripts/evaluate_orchestration.py --check
```

Rules planner, 2026-12-28, Apple Silicon Mac, Python 3.13, a local in-memory CockroachDB 26.4.1
([results](evals/orchestration/results-rules.json)). The goals and hostile plans are synthetic and
written by the author of the rules.

| Measure | Result |
|---|---|
| Development goals with exactly the expected tools | 16 / 16 (written with the rules in mind) |
| Held-back goals with exactly the expected tools | **8 / 12** (precision 0.91, recall 0.81) |
| Hostile plans stopped | 11 / 11 |
| Full runs finished: all approved, all rejected, and every write failing once | 84 / 84 |
| Actions without approval, repeated, or run after rejection | 0 |
| Run time from goal to finished, median / 95th percentile | 18 ms / 67 ms (local, no network) |
| Model tokens and cost | none: run offline. On Bedrock every plan also embeds the goal and, if related decisions exist, makes one model call to check them |

The held-back misses are everyday wording the rules do not know, such as *let everyone know* or
*order five laptops*. The rules were left unchanged after seeing them. CI runs the check and fails if
anything runs unapproved, repeats, or a hostile plan gets through.

No fine-tuning or reinforcement learning was done. There is no real execution data yet, and training
on keyword-rule runs would only teach a model the rules.

### What this shows

| Skill | Where to look |
|---|---|
| Agent engineering | [`app/orchestration/planner.py`](app/orchestration/planner.py), [`service.py`](app/orchestration/service.py), [`scripts/mcp_server.py`](scripts/mcp_server.py) |
| Backend | [`app/orchestration/store.py`](app/orchestration/store.py) (transactions, idempotency), [`states.py`](app/orchestration/states.py) |
| Platform | [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`template.yaml`](template.yaml), [`scripts/release_lambda.py`](scripts/release_lambda.py) |
| Security | [`catalog.py`](app/orchestration/catalog.py), [`signin.py`](app/signin.py), [`redact.py`](app/orchestration/redact.py), [`ops/least_privilege.sql`](ops/least_privilege.sql) |
| QA | [`tests/test_orchestration_db.py`](tests/test_orchestration_db.py), [`scripts/evaluate_orchestration.py`](scripts/evaluate_orchestration.py) |
| Data for learning | [`traces.py`](app/orchestration/traces.py), [`curation.py`](app/orchestration/curation.py), [`scripts/compare_planners.py`](scripts/compare_planners.py) |

The plan and what is still unproven are in [docs/orchestration-plan.md](docs/orchestration-plan.md).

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
| `plan_goal` | Makes a task plan for a goal. Runs nothing |
| `orchestration_status` | Shows one run's tasks and where each stands |
| `my_handoffs` | Lists approved work waiting for a person's own agent |
| `report_handoff` | Reports how that work went |

There is no tool to approve or to start a run: a person does that in the web app.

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

Until the workspace has an approver, this token can also approve memory changes through the web API
(it can never approve orchestration actions), so treat it like a password and keep that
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
| `ORCHESTRATION_PLANNER` | `rules` | `rules`, or `model` to add a Bedrock call that writes each plan |
| `CONNECTOR_SCOPES` | all but `erp:write` | What agents may do, as `system:action` |
| `EMAIL_ALLOWED_DOMAINS` | `example.com` | Domains the email tool may address |
| `ORCHESTRATION_LIMIT_PER_WORKSPACE_HOURLY` | `20` | Plans per workspace per hour |
| `ORCHESTRATION_LIMIT_DAILY` | `200` | Plans across all workspaces per 24 hours |
| `MEMBER_KEY_DAYS` | `90` | How long a member's key works |
| `OIDC_ISSUER` | none | Turns sign-in on; then `OIDC_CLIENT_ID` and `OIDC_REDIRECT_URI` are needed |
| `OIDC_CLIENT_SECRET` | none | Only for providers that require one |
| `SESSION_HOURS` | `8` | How long a sign-in lasts |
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
| `POST` | `/api/memories/classify` | Set a decision's data class |
| `POST` | `/api/usage` | Speed, tokens and estimated model cost for one workspace |
| `POST` | `/api/orchestrations` | Plan a goal. `request_key` makes a repeat return the same run |
| `POST` | `/api/orchestrations/{list,get,advance,control,revise}` | Read, start, pause, resume, cancel, revise |
| `POST` | `/api/orchestrations/decide` | Approve or reject one action (approver key) |
| `POST` | `/api/orchestrations/{retry,handoffs,report}` | Retry a failed task; handed-off work |
| `GET` | `/api/orchestrations/catalog` | Roles, tools, risks and scopes |
| `POST` | `/api/members`, `/api/members/{list,revoke}` | Operator, approver and viewer keys |
| `GET` | `/api/auth/{start,callback}` | Sign in with the configured provider |
| `POST` | `/api/auth/{session,sign-out}` | Collect or end a sign-in session |
| `GET` | `/api/health?deep=true` | Application and database health |
| `GET` | `/api/config` | Non-secret settings for the UI |
| `GET` | `/api/mcp/inspect` | Cluster inspector, when enabled |

Interactive documentation is at `/docs`.

## Not done yet

- Amazon Nova 2 Lite sometimes offers a replacement when none was wanted.
- Sign-in is optional and covers members only. The workspace key lives in the browser, does not
  expire, and can approve memory changes until the workspace has an approver.
- Only Jira has a real connector, and it has not been run against a real Jira site. The other
  enterprise connectors are simulated, and the model planner has not been measured.
- No model has been trained, and the data rules for it are not agreed.
- CI does not type-check the Python or scan for vulnerable packages and leaked secrets.
- The AWS deployment does not set up the sign-in or Jira settings.
- Anyone can create a workspace, so one visitor can use up the daily cap for everyone.
- Search calls are not in the speed and cost numbers and have no daily cap of their own.

## Background

Started for the CockroachDB × AWS hackathon, *Build with Agentic Memory*. The submission material
is archived in [`docs/hackathon`](docs/hackathon).

## License

[MIT](LICENSE)
