#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json

from app.config import get_settings
from app.mcp_inspector import CockroachMCPInspector


async def async_main() -> None:
    settings = get_settings()
    inspector = CockroachMCPInspector(
        url=settings.cockroach_mcp_url,
        api_key=settings.cockroach_mcp_api_key,
        cluster_id=settings.cockroach_cluster_id,
        database=settings.cockroach_database,
        enabled=settings.mcp_inspector_enabled,
    )
    result = await inspector.inspect()
    print(json.dumps(result.model_dump(mode="json"), indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(async_main())
