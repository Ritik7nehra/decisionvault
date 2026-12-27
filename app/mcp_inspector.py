from __future__ import annotations

import json
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.models import MCPInspectResponse


class CockroachMCPInspector:
    """Fixed-purpose, read-only client for CockroachDB Cloud Managed MCP."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        cluster_id: str,
        database: str,
        enabled: bool,
    ) -> None:
        self.url = url
        self.api_key = api_key.strip()
        self.cluster_id = cluster_id.strip()
        self.database = database.strip() or "defaultdb"
        self.enabled = enabled

    @property
    def configured(self) -> bool:
        return bool(self.enabled and self.api_key and self.cluster_id)

    async def inspect(self) -> MCPInspectResponse:
        if not self.configured:
            return MCPInspectResponse(
                configured=False,
                errors=[
                    "Managed MCP inspector is off or not configured. It needs "
                    "MCP_INSPECTOR_ENABLED=true, COCKROACH_MCP_API_KEY and "
                    "COCKROACH_CLUSTER_ID."
                ],
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "mcp-cluster-id": self.cluster_id,
        }
        errors: list[str] = []
        tools_result: list[str] = []
        database_result: Any | None = None
        tables_result: Any | None = None
        memory_schema_result: Any | None = None
        memory_counts_result: Any | None = None
        protocol_version: str | None = None

        try:
            timeout = httpx2.Timeout(30.0, read=60.0)
            async with httpx2.AsyncClient(
                headers=headers,
                timeout=timeout,
                follow_redirects=True,
            ) as http_client:
                transport = streamable_http_client(self.url, http_client=http_client)
                async with Client(transport) as client:
                    protocol_version = str(getattr(client, "protocol_version", "")) or None
                    listed = await client.list_tools()
                    tools = listed.tools
                    tools_result = sorted(tool.name for tool in tools)
                    tool_map = {tool.name: tool for tool in tools}

                    database_result = await self._safe_call(
                        client,
                        tool_map,
                        "list_databases",
                        {"limit": 100, "offset": 0},
                        errors,
                    )
                    tables_result = await self._safe_call(
                        client,
                        tool_map,
                        "list_tables",
                        {"database": self.database, "limit": 100, "offset": 0},
                        errors,
                    )
                    memory_schema_result = await self._safe_call(
                        client,
                        tool_map,
                        "get_table_schema",
                        {
                            "database": self.database,
                            "schema": "public",
                            "table": "memories",
                        },
                        errors,
                    )
                    memory_counts_result = await self._safe_call(
                        client,
                        tool_map,
                        "select_query",
                        {
                            "database": self.database,
                            "query": (
                                "SELECT status, count(*) AS memory_count "
                                "FROM public.memories GROUP BY status ORDER BY status"
                            ),
                        },
                        errors,
                    )
        except Exception as exc:
            errors.append(f"Managed MCP connection: {exc}")

        return MCPInspectResponse(
            configured=True,
            protocol_version=protocol_version,
            tools=tools_result,
            database_result=database_result,
            tables_result=tables_result,
            memory_schema_result=memory_schema_result,
            memory_counts_result=memory_counts_result,
            errors=errors,
        )

    async def _safe_call(
        self,
        client: Client,
        tool_map: dict[str, Any],
        name: str,
        desired: dict[str, Any],
        errors: list[str],
    ) -> Any | None:
        tool = tool_map.get(name)
        if tool is None:
            errors.append(f"MCP tool {name} is not available")
            return None
        try:
            arguments = self._arguments_for_tool(tool, desired)
            result = await client.call_tool(name, arguments)
            serialized = self._serialize_result(result)
            if bool(getattr(result, "is_error", False)):
                errors.append(f"{name}: {serialized}")
                return None
            return serialized
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            return None

    @staticmethod
    def _arguments_for_tool(tool: Any, desired: dict[str, Any]) -> dict[str, Any]:
        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}
        properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
        aliases = {
            "database": ("database", "database_name"),
            "schema": ("schema", "schema_name"),
            "table": ("table", "table_name"),
            "query": ("query", "sql", "statement"),
            "limit": ("limit",),
            "offset": ("offset",),
        }
        arguments: dict[str, Any] = {}
        for concept, candidates in aliases.items():
            if concept not in desired:
                continue
            for candidate in candidates:
                if candidate in properties:
                    arguments[candidate] = desired[concept]
                    break
        return arguments

    @staticmethod
    def _serialize_result(result: Any) -> Any:
        structured = getattr(result, "structured_content", None)
        if structured is not None:
            return structured
        structured = getattr(result, "structuredContent", None)
        if structured is not None:
            return structured

        output: list[Any] = []
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", None)
            if text is None:
                output.append(str(item))
                continue
            try:
                output.append(json.loads(text))
            except Exception:
                output.append(text)
        if len(output) == 1:
            return output[0]
        return output
