import assert from "node:assert/strict";
import { test } from "node:test";

import {
  dollars,
  duration,
  filterMemories,
  matchReasons,
  modelName,
  replacementLinks,
  searchResults,
  stageBreakdown,
  statusCounts,
  tourProgress,
} from "../src/format.ts";
import type { FoundMemory, Memory, MemoryStatus } from "../src/types.ts";

const memory = (id: string, status: MemoryStatus, extra: Partial<Memory> = {}): Memory => ({
  id,
  status,
  memory_type: "decision",
  data_class: "internal",
  subject: `subject ${id}`,
  content: `content ${id}`,
  stance: "",
  importance: 3,
  confidence: 1,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  superseded_by_id: null,
  replaces_memory_ids: [],
  ...extra,
});

test("times and money read naturally", () => {
  assert.equal(duration(null), "–");
  assert.equal(duration(340), "340 ms");
  assert.equal(duration(2150), "2.15 s");
  assert.equal(dollars(0), "$0.0000");
  assert.equal(dollars(0.00001), "under $0.0001");
  assert.equal(dollars(0.0012), "$0.0012");
});

test("model ids get short names and unknown ids are kept", () => {
  assert.equal(modelName("us.amazon.nova-2-lite-v1:0"), "Nova 2 Lite");
  assert.equal(modelName("deterministic-local-dev"), "Offline rules");
  assert.equal(modelName("some.other-model"), "some.other-model");
});

test("waiting changes are listed first and every search word must match", () => {
  const list = [
    memory("a", "active", { content: "Use OAuth with PKCE" }),
    memory("b", "proposed", { content: "Use JWT only" }),
    memory("c", "rejected", { content: "Use OAuth without PKCE" }),
  ];
  assert.deepEqual(filterMemories(list).map((item) => item.id), ["b", "a", "c"]);
  assert.deepEqual(filterMemories(list, { query: "oauth pkce" }).map((item) => item.id), ["a", "c"]);
  assert.deepEqual(filterMemories(list, { status: "active", query: "jwt" }), []);
  assert.deepEqual(statusCounts(list), { all: 3, active: 1, proposed: 1, superseded: 0, rejected: 1 });
});

test("search results keep the server's order and say why they matched", () => {
  const stored = [memory("a", "active", { replaces_memory_ids: ["z"] }), memory("b", "superseded")];
  const found: FoundMemory[] = [
    { ...memory("b", "superseded"), similarity: 0.4, matched_by: ["meaning", "words"] },
    { ...memory("a", "active"), similarity: -0.1, matched_by: ["meaning"] },
  ];
  const results = searchResults(found, stored);
  assert.deepEqual(results.map((item) => item.id), ["b", "a"]);
  assert.deepEqual(results[1].replaces_memory_ids, ["z"]);
  assert.deepEqual(matchReasons(results[0]).map((reason) => reason.label), ["Has your words", "40% close in meaning"]);
  assert.deepEqual(matchReasons(results[1]).map((reason) => reason.label), ["0% close in meaning"]);
});

test("replacement history links both directions", () => {
  const list = [
    memory("old", "superseded", { superseded_by_id: "new" }),
    memory("new", "active"),
    memory("next", "proposed", { replaces_memory_ids: ["new", "gone"] }),
  ];
  const links = replacementLinks(list);
  assert.equal(links.get("old")!.replacedBy!.id, "new");
  assert.deepEqual(links.get("new")!.replaces.map((item) => item.id), ["old"]);
  assert.deepEqual(links.get("next")!.wouldReplace.map((item) => item.id), ["new"]);
});

test("the tour follows what is stored", () => {
  assert.equal(tourProgress([]).step, 1);
  assert.equal(tourProgress([memory("a", "active")]).step, 2);
  assert.equal(tourProgress([memory("a", "active"), memory("b", "proposed")]).step, 3);
  assert.equal(tourProgress([memory("a", "active"), memory("b", "rejected")]).step, 0);
  assert.equal(tourProgress([memory("a", "superseded"), memory("b", "active")]).step, 0);
});

test("stage shares add up to one and survive missing numbers", () => {
  const stages = stageBreakdown({ avg_embed_ms: 100, avg_search_ms: 100, avg_plan_ms: 200 });
  assert.deepEqual(stages.map((stage) => stage.share), [0.25, 0.25, 0.5]);
  const none = stageBreakdown({ avg_embed_ms: null, avg_search_ms: null, avg_plan_ms: null });
  assert.deepEqual(none.map((stage) => stage.share), [0, 0, 0]);
});
