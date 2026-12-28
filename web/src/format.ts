// Pure helpers: no page access, so they are tested with `node --test`.

import type { FoundMemory, Memory, MemoryStatus, MemoryType, Usage } from "./types.ts";

export const TYPE_LABELS: Record<MemoryType, string> = {
  decision: "Decision",
  constraint: "Constraint",
  preference: "Preference",
  fact: "Fact",
  task: "Task",
};

export const STATUS_LABELS: Record<MemoryStatus, string> = {
  active: "Active",
  proposed: "Waiting for you",
  superseded: "Replaced",
  rejected: "Rejected",
};

export type StatusFilter = "all" | MemoryStatus;

export function duration(ms: number | null): string {
  if (ms === null) return "–";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
}

export function dollars(amount: number): string {
  return amount > 0 && amount < 0.0001 ? "under $0.0001" : `$${amount.toFixed(4)}`;
}

export function shortDate(iso: string): string {
  return new Date(iso).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function clockTime(date: Date): string {
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function modelName(id: string): string {
  if (id === "deterministic-local-dev") return "Offline rules";
  if (id.includes("nova-2-lite")) return "Nova 2 Lite";
  return id;
}

export function percent(similarity: number): number {
  return Math.round(Math.max(0, Math.min(1, similarity)) * 100);
}

export function statusCounts(memories: Memory[]): Record<StatusFilter, number> {
  const counts = { all: memories.length, active: 0, proposed: 0, superseded: 0, rejected: 0 };
  for (const memory of memories) counts[memory.status] += 1;
  return counts;
}

// Changes waiting for a person come first; otherwise the server's order is kept.
export function filterMemories(
  memories: Memory[],
  { status = "all", query = "" }: { status?: StatusFilter; query?: string } = {},
): Memory[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const matching = memories.filter((memory) => {
    if (status !== "all" && memory.status !== status) return false;
    const text = `${memory.subject} ${memory.content} ${memory.memory_type}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
  const waiting = matching.filter((memory) => memory.status === "proposed");
  return [...waiting, ...matching.filter((memory) => memory.status !== "proposed")];
}

export interface Links {
  replacedBy: Memory | null;
  replaces: Memory[];
  wouldReplace: Memory[];
}

export const NO_LINKS: Links = { replacedBy: null, replaces: [], wouldReplace: [] };

// For each record: what replaced it, what it replaced, and what it asks to replace.
export function replacementLinks(memories: Memory[]): Map<string, Links> {
  const byId = new Map(memories.map((memory) => [memory.id, memory]));
  const links = new Map<string, Links>(
    memories.map((memory) => [memory.id, { replacedBy: null, replaces: [], wouldReplace: [] }]),
  );
  for (const memory of memories) {
    const own = links.get(memory.id)!;
    const newer = memory.superseded_by_id ? byId.get(memory.superseded_by_id) : undefined;
    if (newer) {
      own.replacedBy = newer;
      links.get(newer.id)!.replaces.push(memory);
    }
    if (memory.status === "proposed") {
      own.wouldReplace = memory.replaces_memory_ids.flatMap((id) => byId.get(id) ?? []);
    }
  }
  return links;
}

// Server results keep their ranking but take the fuller record the page already has.
export function searchResults(found: FoundMemory[], memories: Memory[]): FoundMemory[] {
  const byId = new Map(memories.map((memory) => [memory.id, memory]));
  return found.map((result) => ({
    ...result,
    ...byId.get(result.id),
    similarity: result.similarity,
    matched_by: result.matched_by,
  }));
}

export function matchReasons(result: FoundMemory): { kind: "words" | "meaning"; label: string }[] {
  const reasons: { kind: "words" | "meaning"; label: string }[] = [];
  if (result.matched_by.includes("words")) reasons.push({ kind: "words", label: "Has your words" });
  reasons.push({ kind: "meaning", label: `${percent(result.similarity)}% close in meaning` });
  return reasons;
}

// Where the person is in the guided tour, worked out from what is stored.
export function tourProgress(memories: Memory[]) {
  const has = (...statuses: MemoryStatus[]) =>
    memories.some((memory) => statuses.includes(memory.status));
  const recorded = has("active", "superseded");
  const decided = has("rejected", "superseded");
  const contradicted = decided || has("proposed");
  const step: 0 | 1 | 2 | 3 = !recorded ? 1 : !contradicted ? 2 : !decided ? 3 : 0;
  return { recorded, contradicted, decided, step };
}

export function stageBreakdown(
  usage: Pick<Usage, "avg_embed_ms" | "avg_search_ms" | "avg_plan_ms">,
) {
  const stages = [
    { key: "embed", label: "Reading the message", ms: usage.avg_embed_ms ?? 0 },
    { key: "search", label: "Searching memory", ms: usage.avg_search_ms ?? 0 },
    { key: "plan", label: "Model thinking", ms: usage.avg_plan_ms ?? 0 },
  ];
  const total = stages.reduce((sum, stage) => sum + stage.ms, 0);
  return stages.map((stage) => ({ ...stage, share: total ? stage.ms / total : 0 }));
}
