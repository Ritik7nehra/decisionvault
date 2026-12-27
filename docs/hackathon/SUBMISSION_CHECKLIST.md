# DecisionVault Submission Checklist

**Deadline:** August 18, 2026 at 5:00 PM EDT  
Submit before the deadline rather than treating upload completion as instantaneous.

This checklist maps directly to the hackathon’s **What to Submit** section, then adds the minimum technical checks needed to keep the demo from failing during judging.

## 1. Public open-source repository URL

- [ ] Create a GitHub repository named `decisionvault` or another clear project name.
- [ ] Push the complete contents of this project directory, not the ZIP file alone.
- [ ] Set repository visibility to **Public**.
- [ ] Open the repository in a logged-out/incognito browser and confirm it loads.
- [ ] Copy the public repository URL into the Devpost submission.
- [ ] Replace `REPLACE_WITH_PUBLIC_GITHUB_URL` in `README.md` and `DEVPOST_SUBMISSION.md`.

## 2. Necessary source code

- [ ] Confirm `app/agent.py`, `app/ai.py`, `app/db.py`, `app/main.py`, and `app/mcp_inspector.py` are present.
- [ ] Confirm `app/static/` contains the working browser UI.
- [ ] Confirm `migrations/001_init.sql` contains the CockroachDB tables and `VECTOR INDEX memory_embedding_idx`.
- [ ] Confirm `template.yaml` contains the AWS Lambda/API Gateway deployment and Bedrock permission.
- [ ] Confirm `scripts/migrate.py`, `scripts/verify_bedrock.py`, `scripts/verify_mcp.py`, and `scripts/smoke_test.py` are present.
- [ ] Confirm tests and `.github/workflows/ci.yml` are present.
- [ ] Remove `.venv`, `.aws-sam`, `__pycache__`, test caches, and local build output before pushing.

## 3. Clear README documentation

- [ ] README explains the problem and the fresh-session contradiction “wow” moment.
- [ ] README clearly states that CockroachDB is the persistent memory/system of record.
- [ ] README contains an architecture diagram and request flow.
- [ ] README documents every memory table and important column.
- [ ] README contains local setup, migration, verification, run, test, and smoke-test commands.
- [ ] README contains AWS SAM deployment instructions.
- [ ] README includes security, reliability, observability, and scalability decisions.
- [ ] README contains a section for each judging criterion.
- [ ] README’s repository, demo, and video placeholders have been replaced with real URLs.

## 4. Required dependencies

- [ ] `requirements.txt` installs successfully in a clean Python 3.12 environment.
- [ ] `requirements-dev.txt` installs successfully.
- [ ] `pip check` reports no broken dependencies.
- [ ] `sam build --use-container` succeeds.
- [ ] The deployed Lambda package starts without missing-module errors.

## 5. Example configuration or dataset

- [ ] `.env.example` is committed.
- [ ] `.env.example` contains placeholders only—no real database password, MCP key, token, or AWS secret.
- [ ] `mcp-config.example.json` contains placeholders only.
- [ ] The built-in two-message demo provides all example data needed; no external dataset is required.

## 6. Setup and run instructions make the project functional

- [ ] Follow README setup from a fresh clone at least once.
- [ ] `python scripts/migrate.py` completes against the demo CockroachDB cluster.
- [ ] `python scripts/verify_bedrock.py` returns a 256-dimensional embedding and a valid plan.
- [ ] `python scripts/verify_mcp.py` lists tools and the live `memories` schema.
- [ ] `uvicorn app.main:app --host 0.0.0.0 --port 8000` starts locally.
- [ ] `BASE_URL=http://localhost:8000 python scripts/smoke_test.py` reports a conflict.

## 7. Open-source license visible at repository top level

- [ ] `LICENSE` exists at the repository root.
- [ ] It contains the MIT License and correct copyright holder/year.
- [ ] GitHub recognizes the repository as MIT licensed.
- [ ] The license is visible near the top of the repository page.
- [ ] In GitHub’s **About** settings, add a concise description and the deployed demo website URL.

## 8. Functional demo app URL

- [ ] Deploy with `sam deploy --guided`.
- [ ] Copy the CloudFormation `DemoUrl` output.
- [ ] Replace `REPLACE_WITH_DEPLOYED_DEMO_URL` in README and Devpost text.
- [ ] Open the URL in an incognito window with no local credentials cached.
- [ ] Create a workspace successfully.
- [ ] Store the OAuth decision successfully.
- [ ] Start a fresh session successfully.
- [ ] Submit the JWT-only replacement and receive `conflict_detected: true`.
- [ ] Confirm the old memory becomes `superseded` and the new memory is `active`.
- [ ] Confirm **Verify Managed MCP** returns live cluster data.
- [ ] Confirm `/api/health?deep=true` reports a working database.
- [ ] Keep the demo cluster and AWS stack running through the judging period.

## 9. Public video under 3 minutes

- [ ] Follow `VIDEO_SCRIPT.md`.
- [ ] Final duration is below 3:00; target 2:50–2:58.
- [ ] The first memory write is visible.
- [ ] The fresh-session boundary is visible.
- [ ] Semantic retrieval and conflict detection are visible.
- [ ] Active/superseded memory evolution is visible.
- [ ] Managed MCP output is visible.
- [ ] AWS Lambda/API Gateway and Bedrock evidence are visible.
- [ ] Public GitHub repository and MIT license are visible.
- [ ] No secrets or personal account identifiers are visible.
- [ ] Upload to YouTube or Vimeo.
- [ ] Set visibility to **Public**.
- [ ] Test the video link while logged out.
- [ ] Replace `REPLACE_WITH_YOUTUBE_OR_VIMEO_URL` in README and Devpost text.

## 10. Identify CockroachDB tools used and how

- [ ] Select **CockroachDB Distributed Vector Indexing** in the submission.
- [ ] State that it stores/searches Titan embeddings in `memories.embedding VECTOR(256)`.
- [ ] State that the prefix vector index scopes nearest-neighbor search by `workspace_id`.
- [ ] State that only active decisions are retrieved and that retrieval changes the agent’s answer/action.
- [ ] Select **CockroachDB Cloud Managed MCP Server** in the submission.
- [ ] State that the app uses the managed HTTPS endpoint with API-key authentication and cluster scoping.
- [ ] State that it discovers tools and invokes fixed read-only database/table/schema/count checks.
- [ ] Avoid claiming MCP performs the main memory write; transactional SQL performs writes and MCP is the audit/inspection plane.

## 11. Identify AWS services used and how

- [ ] Select **Amazon Bedrock**.
- [ ] State that Nova 2 Lite produces the validated agent action plan and response.
- [ ] State that Titan Text Embeddings V2 produces normalized 256-dimensional vectors.
- [ ] Select **AWS Lambda** if Devpost allows multiple AWS services.
- [ ] State that Lambda hosts the FastAPI agent via Mangum.
- [ ] Mention API Gateway for the public HTTP demo and X-Ray for tracing.
- [ ] Do not claim S3, ECS, EKS, SageMaker, or Bedrock Agents unless you actually add and demonstrate them.

## 12. Optional architecture diagram

- [ ] Include `docs/architecture.svg` in the repository.
- [ ] Ensure it renders inside README.
- [ ] Upload the same diagram to Devpost if an image field is available.
- [ ] Use the diagram briefly in the video.

## 13. Optional CockroachDB feedback

- [ ] Add one concise, honest feedback paragraph to Devpost.
- [ ] Mention what worked well: one managed MCP endpoint, tool discovery, structured results, SQL/vector data in one system.
- [ ] Mention one constructive improvement: publish versioned machine-readable tool input schemas/examples and a small official Python API-key client sample.

## Judging-criteria checks

### Agentic Memory Design

- [ ] Demo begins with an empty ledger.
- [ ] Memory survives a fresh conversation.
- [ ] Retrieved memory changes agent behavior.
- [ ] The replacement creates a lifecycle transition, not just another chat row.

### Technical Implementation

- [ ] Vector query is real and uses `<=>` cosine distance.
- [ ] `memory_embedding_idx` exists on the live cluster.
- [ ] Bedrock is active; `AI_MODE` is not `deterministic` in the video.
- [ ] Managed MCP returns live results.
- [ ] Unknown model-returned IDs cannot update arbitrary memories.

### Real-World Impact

- [ ] Devpost explanation names architecture drift, repeated debates, security inconsistency, and lost rationale.
- [ ] The target user is clear: engineering teams and long-running coding/operations agents.

### Production Readiness

- [ ] Database URL uses TLS.
- [ ] Application SQL user follows least-privilege guidance.
- [ ] Dedicated MCP service account is scoped to the hackathon cluster.
- [ ] No real secrets are committed.
- [ ] Health check, request IDs, run traces, transaction retries, and X-Ray are working.
- [ ] Demo is tested after a cold start.

### Creativity & Originality

- [ ] Explain that this is decision lifecycle memory, not chat-history replay.
- [ ] Show contradiction detection and atomic supersession as the differentiator.

## Secret and privacy sweep

Run these before pushing:

```bash
git status --short
git ls-files | grep -E '(^|/)(\.env|\.venv|\.aws-sam|__pycache__)' && echo "REMOVE MATCHES"
grep -RInE '(AKIA[0-9A-Z]{16}|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|postgresql://[^:]+:[^@]+@)' \
  --exclude-dir=.git --exclude='.env.example' .
```

Then manually inspect:

- [ ] `.env` is untracked.
- [ ] No database hostname/password appears in screenshots or video.
- [ ] No MCP API key appears in source, logs, terminal history, video, or SAM config.
- [ ] No AWS access key appears anywhere.
- [ ] Rotate any credential that was accidentally displayed.

## Final 15-minute sequence

- [ ] Push the final commit.
- [ ] Confirm GitHub Actions is green, or at minimum run tests locally.
- [ ] Reopen the public repo logged out.
- [ ] Reopen the demo logged out and perform the two-message flow.
- [ ] Reopen the public video logged out and confirm duration.
- [ ] Paste all three URLs into Devpost.
- [ ] Paste the tool/service explanations from `DEVPOST_SUBMISSION.md`.
- [ ] Preview the complete Devpost submission.
- [ ] Confirm no placeholder text remains.
- [ ] Submit before the deadline.
- [ ] Save a screenshot of the Devpost confirmation page.
