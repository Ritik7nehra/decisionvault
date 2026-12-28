import type {
  ChatResponse,
  Config,
  FoundMemory,
  McpResult,
  Memory,
  Usage,
  Workspace,
} from "./types.ts";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : payload.hint;
    throw new ApiError(detail || `Request failed (${response.status})`, response.status);
  }
  return payload as T;
}

const credentials = (workspace: Workspace) => ({
  workspace_id: workspace.id,
  workspace_token: workspace.token,
});

export const api = {
  config: () => request<Config>("/api/config"),
  createWorkspace: (name: string) =>
    request<{ workspace_id: string; workspace_token: string; name: string }>("/api/workspaces", {
      name,
    }),
  createConversation: (workspace: Workspace, label: string) =>
    request<{ conversation_id: string }>("/api/conversations", {
      ...credentials(workspace),
      label,
    }),
  chat: (workspace: Workspace, conversationId: string | null, message: string) =>
    request<ChatResponse>("/api/chat", {
      ...credentials(workspace),
      conversation_id: conversationId,
      message,
    }),
  memories: (workspace: Workspace) =>
    request<Memory[]>("/api/memories/list", { ...credentials(workspace), limit: 80 }),
  search: (workspace: Workspace, query: string) =>
    request<FoundMemory[]>("/api/memories/search", { ...credentials(workspace), query }),
  resolve: (workspace: Workspace, memoryId: string, approve: boolean) =>
    request<object>("/api/memories/resolve", {
      ...credentials(workspace),
      memory_id: memoryId,
      approve,
    }),
  usage: (workspace: Workspace) => request<Usage>("/api/usage", credentials(workspace)),
  inspectMcp: () => request<McpResult>("/api/mcp/inspect"),
};
