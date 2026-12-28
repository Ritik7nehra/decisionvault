import type {
  ChatResponse,
  Config,
  DataClass,
  FoundMemory,
  McpResult,
  Memory,
  Run,
  RunSummary,
  RunTask,
  Usage,
  Workspace,
} from "./types.ts";

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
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
    throw new ApiError(detail || `Request failed (${response.status})`, response.status, payload.code);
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
  classify: (workspace: Workspace, memoryId: string, dataClass: DataClass) =>
    request<object>("/api/memories/classify", {
      ...credentials(workspace),
      memory_id: memoryId,
      data_class: dataClass,
    }),
  // Sign-in ends on this page with a one-time code, swapped here for a session key.
  signInSession: (workspaceId: string, code: string) =>
    request<{ key: string; role: string; name: string; expires_at: string }>("/api/auth/session", {
      workspace_id: workspaceId,
      code,
    }),
  signOut: (workspace: Workspace, key: string) =>
    request<object>("/api/auth/sign-out", { workspace_id: workspace.id, workspace_token: key }),
  usage: (workspace: Workspace) => request<Usage>("/api/usage", credentials(workspace)),
  inspectMcp: () => request<McpResult>("/api/mcp/inspect"),

  runs: (workspace: Workspace) =>
    request<RunSummary[]>("/api/orchestrations/list", credentials(workspace)),
  run: (workspace: Workspace, runId: string) =>
    request<Run>("/api/orchestrations/get", { ...credentials(workspace), run_id: runId }),
  createRun: (workspace: Workspace, goal: string) =>
    request<Run>("/api/orchestrations", { ...credentials(workspace), goal }),
  advance: (workspace: Workspace, runId: string) =>
    request<Run>("/api/orchestrations/advance", { ...credentials(workspace), run_id: runId }),
  control: (workspace: Workspace, runId: string, action: "pause" | "resume" | "cancel") =>
    request<Run>("/api/orchestrations/control", {
      ...credentials(workspace),
      run_id: runId,
      action,
    }),
  revise: (workspace: Workspace, runId: string, goal: string) =>
    request<Run>("/api/orchestrations/revise", { ...credentials(workspace), run_id: runId, goal }),
  // Approving uses the approver's key, not the workspace token.
  decide: (workspace: Workspace, approverKey: string, runId: string, task: RunTask, approve: boolean) =>
    request<Run>("/api/orchestrations/decide", {
      workspace_id: workspace.id,
      workspace_token: approverKey,
      run_id: runId,
      task_id: task.id,
      action_hash: task.action_hash,
      approve,
    }),
  retry: (workspace: Workspace, runId: string, taskId: string) =>
    request<Run>("/api/orchestrations/retry", {
      ...credentials(workspace),
      run_id: runId,
      task_id: taskId,
    }),
  report: (workspace: Workspace, runId: string, taskId: string, summary: string) =>
    request<Run>("/api/orchestrations/report", {
      ...credentials(workspace),
      run_id: runId,
      task_id: taskId,
      succeeded: true,
      summary,
    }),
  addApprover: (workspace: Workspace) =>
    request<{ key: string }>("/api/members", {
      ...credentials(workspace),
      name: "Approver",
      role: "approver",
    }),
};
