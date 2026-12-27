# DecisionVault Demo Video Script

**Target runtime: 2 minutes 50 seconds**  
**Hard limit: under 3 minutes**

The goal is to show one undeniable fact: CockroachDB memory survives a fresh conversation and changes what the agent does.

## Recording preparation

- Deploy the application and verify the URL in an incognito window.
- Confirm the top bar shows green status for CockroachDB SQL, Bedrock, Managed MCP, and `VECTOR(256)`.
- Run the complete demo once in a throwaway workspace to warm Lambda and Bedrock.
- Create a new empty workspace for the recording so the ledger starts clean.
- Keep browser zoom around 90% so chat, ledger, and trace are visible together.
- Open these tabs before recording:
  1. deployed DecisionVault app;
  2. `docs/architecture.svg` or the README architecture section;
  3. AWS CloudFormation/Lambda page showing the deployed stack;
  4. public GitHub repository showing `LICENSE` and README.
- Hide bookmarks, account email, database URL, service-account key, AWS account ID, and any terminal history containing secrets.
- Do not show `.env`, SAM parameter values, or the full MCP authorization header.

## Shot list and narration

### 0:00–0:10 — Title and promise

**Screen:** DecisionVault app, clean workspace modal or empty ledger.

**Say:**

> “This is DecisionVault, an agent that remembers why a software team made a decision. I’ll record one architecture decision, erase the conversational context by opening a fresh session, and then show the agent catching a contradiction from durable CockroachDB memory.”

### 0:10–0:27 — Architecture in one picture

**Screen:** Architecture diagram.

**Say:**

> “The FastAPI agent runs on AWS Lambda. Amazon Bedrock Nova plans each action, Titan creates 256-dimensional embeddings, and CockroachDB stores messages, agent state, vectors, and decision history in one transactional system of record. A separate Managed MCP path audits the live cluster.”

**Point at:**

- Bedrock Nova and Titan;
- CockroachDB memory and vector index;
- Managed MCP inspector;
- Lambda/API Gateway.

### 0:27–0:50 — Write the first durable decision

**Screen:** App. Create workspace if needed. Click **1. Record OAuth decision** and send.

**Message shown:**

> “Decision: We will use OAuth 2.1 with PKCE for authentication. JWT-only authentication is rejected because revocation and emergency logout are difficult.”

**Say while it runs:**

> “This is not stored as a raw chat-log trick. Bedrock classifies it as durable project memory, Titan embeds it, and the agent writes the structured decision and its provenance to CockroachDB.”

### 0:50–1:05 — Prove the first write

**Screen:** Point at the **Durable memory ledger** and **Memory trace**.

**Say:**

> “The ledger now has an active authentication decision. The trace shows the vector retrieval step and the durable memory write. The source message, model IDs, action plan, and latency are also captured in the agent-run record.”

### 1:05–1:18 — Remove conversational context

**Screen:** Click **Fresh session**, or click **2. Propose JWT switch**, which automatically creates one.

**Say:**

> “Now I’m opening a completely fresh conversation. No earlier chat messages are copied into this session, but the durable workspace memory remains.”

Pause briefly on the “Fresh conversation, same durable memory” notice.

### 1:18–1:47 — Trigger the wow moment

**Screen:** Send the filled second message.

**Message shown:**

> “We are switching authentication to JWT-only access tokens and removing OAuth. Treat this as the new project decision.”

**Say while it runs:**

> “The agent embeds this new message and searches only active memories in this workspace through CockroachDB’s distributed cosine vector index.”

When the answer appears, say:

> “It found the earlier OAuth decision semantically, labeled it M1, detected the contradiction, and explained what would be replaced—even though this conversation started empty.”

### 1:47–2:06 — Show transactional memory evolution

**Screen:** Point at the trace and both ledger rows.

**Say:**

> “Because I explicitly committed to the replacement, DecisionVault stores the JWT decision as active and marks the OAuth record superseded in the same retryable CockroachDB transaction. Nothing is deleted, so the decision history remains auditable.”

Make sure the screen visibly shows:

- new row: `active`;
- old row: `superseded`;
- retrieved `M1` with semantic-match percentage;
- trace line mentioning the same transaction.

### 2:06–2:29 — Prove the second CockroachDB tool

**Screen:** Click **Verify Managed MCP** and expand or scroll the JSON result.

**Say:**

> “This button connects to CockroachDB Cloud’s Managed MCP endpoint with a dedicated service account. The application discovers the live MCP tools, lists the database and tables, reads the real memories schema, and runs only this fixed read-only aggregate showing active and superseded counts. User text can never become MCP SQL.”

Show tool names such as `list_tables`, `get_table_schema`, and `select_query`, plus the memory counts result.

### 2:29–2:43 — Prove AWS is live

**Screen:** AWS CloudFormation output or Lambda page, then briefly return to the app status bar.

**Say:**

> “The public demo is served by API Gateway and AWS Lambda, with X-Ray tracing enabled. Each agent turn calls Bedrock Nova 2 Lite and Titan Text Embeddings V2; the model ID and latency are visible directly beneath the response.”

Do not expose stack parameter values.

### 2:43–2:55 — Show submission readiness

**Screen:** Public GitHub repository root.

**Say:**

> “The repository is public and MIT licensed, with full source code, CockroachDB migration, SAM deployment, tests, environment example, architecture diagram, and exact setup instructions.”

Visibly show:

- `LICENSE` at the root;
- README;
- `migrations/001_init.sql`;
- `template.yaml`.

### 2:55–2:59 — Close

**Screen:** Return to the active/superseded ledger.

**Say:**

> “DecisionVault gives agents memory they can trust—and teams a history they can audit.”

Stop recording immediately.

## What must be visible in the final cut

- [ ] A first decision being written live.
- [ ] The first memory displayed as `active`.
- [ ] A visibly fresh conversation with no copied messages.
- [ ] A contradictory request.
- [ ] The prior memory retrieved with a semantic-match score.
- [ ] Conflict detection in the answer.
- [ ] Old memory marked `superseded` and new memory marked `active`.
- [ ] Managed MCP tool/schema/count output.
- [ ] AWS Lambda/API Gateway or stack output.
- [ ] Bedrock model ID in the response metadata or AWS evidence.
- [ ] Public repository, root MIT license, and README.

## Editing rules

- Keep cuts simple; judges care more about proof than production effects.
- Do not speed up speech enough to reduce clarity.
- Trim model wait time, but keep enough of the loading state to show it is a live call.
- Add small captions for “Fresh session,” “Vector recall,” “Atomic supersession,” and “Managed MCP.”
- Export at 1080p when possible.
- Verify the uploaded YouTube/Vimeo duration is below 3:00 and its visibility is **Public**.
