#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `app` importable

from app.config import get_settings  # noqa: E402
from app.mcp_inspector import CockroachMCPInspector  # noqa: E402


async def async_main() -> None:
    settings = get_settings()
    inspector = CockroachMCPInspector(
        url=settings.cockroach_mcp_url,
        api_key=settings.cockroach_mcp_api_key,
        cluster_id=settings.cockroach_cluster_id,
        database=settings.cockroach_database,
        enabled=True,
    )
    result = await inspector.inspect()
    print(json.dumps(result.model_dump(mode="json"), indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(async_main())
