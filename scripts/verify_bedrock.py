#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `app` importable

from app.ai import BedrockAIService  # noqa: E402
from app.config import get_settings  # noqa: E402


def main() -> None:
    settings = get_settings()
    service = BedrockAIService(
        region=settings.aws_region,
        model_id=settings.bedrock_chat_model_id,
        embedding_model_id=settings.bedrock_embedding_model_id,
        embedding_dimension=settings.embedding_dimension,
    )
    vector = service.embed("DecisionVault remembers project architecture decisions.")
    plan = service.plan(
        message="Decision: We will use OAuth 2.1 with PKCE for authentication.",
        history=[],
        memories=[],
    )
    print(f"Embedding dimensions: {len(vector)}")
    print(f"Chat model: {service.model_id}")
    print(plan.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
