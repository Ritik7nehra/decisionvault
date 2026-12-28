// The shapes the API returns. They mirror app/models.py.

export type MemoryType = "decision" | "constraint" | "preference" | "fact" | "task";
export type MemoryStatus = "active" | "proposed" | "superseded" | "rejected";

export interface Memory {
  id: string;
  memory_type: MemoryType;
  subject: string;
  content: string;
  stance: string;
  status: MemoryStatus;
  importance: number;
  confidence: number;
  created_at: string;
  updated_at: string;
  superseded_by_id: string | null;
  replaces_memory_ids: string[];
}

export interface FoundMemory extends Memory {
  similarity: number;
  matched_by: ("meaning" | "words")[];
}

export interface RetrievedMemory extends FoundMemory {
  label: string;
}

export interface MemoryWrite {
  id: string;
  memory_type: string;
  subject: string;
  content: string;
  stance: string;
  importance: number;
  status: "active" | "proposed";
  replaces_memory_ids: string[];
}

export interface ChatResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  answer: string;
  conflict_detected: boolean;
  conflicting_memory_ids: string[];
  retrieved_memories: RetrievedMemory[];
  memory_write: MemoryWrite | null;
  actions: string[];
  agent_run_id: string;
  model_id: string;
  latency_ms: number;
}

export interface Usage {
  hours: number;
  turns: number;
  failed_turns: number;
  median_latency_ms: number | null;
  p95_latency_ms: number | null;
  avg_embed_ms: number | null;
  avg_search_ms: number | null;
  avg_plan_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  embedding_tokens: number;
  estimated_model_cost_usd: number;
}

export interface Config {
  app_name: string;
  app_env: string;
  ai_mode: string;
  aws_region: string;
  bedrock_chat_model_id: string;
  bedrock_embedding_model_id: string;
  embedding_dimension: number;
  database_configured: boolean;
  mcp_configured: boolean;
  mcp_inspector_enabled: boolean;
}

export interface McpResult {
  configured: boolean;
  errors: string[];
}

export interface Workspace {
  id: string;
  token: string;
  name: string;
}
