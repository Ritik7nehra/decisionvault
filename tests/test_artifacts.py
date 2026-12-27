from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_schema_contains_tenant_prefixed_cosine_vector_index() -> None:
    sql = (ROOT / "migrations" / "001_init.sql").read_text(encoding="utf-8")
    assert "embedding VECTOR({{EMBEDDING_DIMENSION}})" in sql
    assert "VECTOR INDEX memory_embedding_idx" in sql
    assert "workspace_id" in sql
    assert "embedding vector_cosine_ops" in sql


def test_required_submission_files_exist() -> None:
    required = [
        "LICENSE",
        "README.md",
        "VIDEO_SCRIPT.md",
        "SUBMISSION_CHECKLIST.md",
        "DEVPOST_SUBMISSION.md",
        "VALIDATION_REPORT.md",
        "template.yaml",
        ".env.example",
    ]
    missing = [name for name in required if not (ROOT / name).exists()]
    assert not missing, f"Missing files: {missing}"


def test_lambda_template_grants_bedrock_invoke_model() -> None:
    template = (ROOT / "template.yaml").read_text(encoding="utf-8")
    assert "bedrock:InvokeModel" in template
    assert "app.main.handler" in template
