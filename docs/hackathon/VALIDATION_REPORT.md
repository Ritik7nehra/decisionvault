# DecisionVault Validation Report

**Validation date:** August 18, 2026  
**Project state:** source and submission artifacts complete; live cloud credentials and deployment URL not present in this build environment.

## Checks completed successfully

The following checks were run against the repository in this bundle:

| Check | Result | What it verifies |
|---|---:|---|
| `pytest -q` | **7 passed** | Agent-plan parsing, normalized embeddings, explicit switch detection, full retrieve/conflict/supersede orchestration, required artifacts, vector-index DDL, and Bedrock IAM declaration. |
| `python scripts/package_check.py` | **Passed** | Required files, README sections, vector-memory lifecycle fields, likely committed-secret patterns, and Python compilation. |
| `python -m compileall -q app scripts tests` | **Passed** | Python syntax across application, scripts, and tests. |
| `node --check app/static/app.js` | **Passed** | Browser JavaScript syntax. |
| `bash -n scripts/bootstrap.sh scripts/deploy_aws.sh` | **Passed** | Shell-script syntax. |
| CloudFormation-aware YAML parse | **Passed** | `template.yaml` structure, including intrinsic tags. |
| Architecture render | **Passed** | `docs/architecture.dot` renders to `docs/architecture.svg`. |
| Static placeholder/secret scan | **Passed** | No AWS access key, private key, or embedded PostgreSQL password found outside intentional examples/placeholders. |

## Deliberately not claimed as completed

This build environment did not contain the project’s CockroachDB, AWS, or Managed MCP credentials. Network package installation was also unavailable. Therefore these credential-dependent steps must be run by the repository owner before submission:

1. Install the pinned dependencies with `pip install -r requirements-dev.txt`.
2. Run `python scripts/migrate.py` against the selected CockroachDB Cloud cluster.
3. Run `python scripts/verify_bedrock.py` with an AWS identity permitted to invoke the configured Nova and Titan models.
4. Run `python scripts/verify_mcp.py` with the CockroachDB Cloud service-account API key and cluster ID.
5. Start the app and run `BASE_URL=http://localhost:8000 python scripts/smoke_test.py`.
6. Run `sam validate --lint`, `sam build --use-container`, and `sam deploy --guided`.
7. Run the same smoke test against the public `DemoUrl` and check the URL in an incognito window.

## Required final acceptance signal

Treat the project as submission-ready only after this command passes against the deployed URL:

```bash
BASE_URL=https://YOUR_DEPLOYED_URL python scripts/smoke_test.py
```

The final line must be:

```text
Smoke test passed: fresh-session recall, conflict detection, and supersession verified.
```

After replacing the GitHub, demo, and video URL placeholders, run:

```bash
python scripts/package_check.py --strict
```

A strict pass, the deployed smoke-test pass, and a successful Managed MCP verification are the three final technical gates before Devpost submission.
