from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_schema_contains_workspace_and_status_prefixed_vector_index() -> None:
    sql = (ROOT / "migrations" / "002_status_prefix_and_usage_index.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE VECTOR INDEX IF NOT EXISTS memory_active_embedding_idx" in sql
    assert "(workspace_id, status, embedding vector_cosine_ops)" in sql


def test_required_project_files_exist() -> None:
    required = ["LICENSE", "README.md", "SECURITY.md", "template.yaml", ".env.example"]
    missing = [name for name in required if not (ROOT / name).exists()]
    assert not missing, f"Missing files: {missing}"


def test_lambda_template_grants_inference_profile_access() -> None:
    template = (ROOT / "template.yaml").read_text(encoding="utf-8")
    assert "inference-profile/${BedrockChatModelId}" in template
    assert "bedrock:InferenceProfileArn" in template
    assert "app.main.handler" in template
