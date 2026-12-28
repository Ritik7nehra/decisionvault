// Renders components to HTML. Vite compiles the TSX, so no test framework is needed.
import assert from "node:assert/strict";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({
  root: fileURLToPath(new URL("..", import.meta.url)),
  server: { middlewareMode: true, hmr: false, ws: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
after(() => server.close());

const { ConflictCard, Message } = await server.ssrLoadModule("/src/components/Messages.tsx");
const { MemoryCard } = await server.ssrLoadModule("/src/components/MemoryCard.tsx");
const { NO_LINKS } = await server.ssrLoadModule("/src/format.ts");

const render = (component: unknown, props: object) =>
  renderToStaticMarkup(createElement(component as never, props));
const nothing = () => {};

const memory = (id: string, status: string, content: string) => ({
  id,
  status,
  content,
  memory_type: "decision",
  subject: "authentication",
  importance: 4,
  created_at: "2026-12-01T10:00:00Z",
  replaces_memory_ids: [],
});

const conflict = (proposed: boolean) => ({
  conflicting_memory_ids: ["old"],
  retrieved_memories: [memory("old", "active", "Use OAuth")],
  memory_write: proposed
    ? { id: "new", status: "proposed", content: "Use JWT only", replaces_memory_ids: ["old"] }
    : null,
});

const card = (stored: object[], proposed = true) =>
  render(ConflictCard, {
    response: conflict(proposed),
    known: new Map(),
    memories: stored,
    resolving: false,
    onResolve: nothing,
  });

test("a waiting change shows both decisions and asks the person", () => {
  const html = card([memory("new", "proposed", "Use JWT only")]);
  assert.match(html, /Current decision.*Use OAuth.*Proposed change.*Use JWT only/);
  assert.match(html, /Approve change.*Keep current/);
});

test("once decided, the buttons give way to what happened", () => {
  const approved = card([memory("new", "active", "Use JWT only")]);
  assert.match(approved, /Approved\. The new decision is in force\./);
  assert.doesNotMatch(approved, /<button/);
  assert.match(card([memory("new", "rejected", "Use JWT only")]), /Kept the current decision\./);
});

test("a conflict that saved nothing says so and offers no buttons", () => {
  const html = card([], false);
  assert.match(html, /Nothing was saved/);
  assert.doesNotMatch(html, /<button|Proposed change/);
});

test("stored and typed text is shown as text, never run as HTML", () => {
  const attack = "<img src=x onerror=alert(1)>";
  const shown = [
    render(MemoryCard, {
      memory: memory("a", "active", attack),
      links: NO_LINKS,
      flash: false,
      resolving: false,
      onJump: nothing,
      onResolve: nothing,
    }),
    render(Message, { item: { kind: "user", key: 1, text: attack, time: new Date() } }),
  ];
  for (const html of shown) {
    assert.match(html, /&lt;img src=x/);
    assert.doesNotMatch(html, /<img/);
  }
});

test("only a search match says why it was found", () => {
  const props = { links: NO_LINKS, flash: false, resolving: false, onJump: nothing, onResolve: nothing };
  const stored = memory("a", "active", "Use OAuth with PKCE");
  assert.doesNotMatch(render(MemoryCard, { ...props, memory: stored }), /close in meaning/);
  const found = { ...stored, similarity: 0.42, matched_by: ["words", "meaning"] };
  assert.match(render(MemoryCard, { ...props, memory: found }), /Has your words.*42% close in meaning/);
});
