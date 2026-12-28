import assert from "node:assert/strict";
import { test } from "node:test";

import { STORAGE_KEY, load, parseSaved, save, serialize } from "../src/storage.ts";

test("a workspace saved by the earlier page is still read", () => {
  assert.equal(STORAGE_KEY, "decisionvault.workspace.v1");
  const saved = parseSaved(
    '{"workspaceId":"w","workspaceToken":"t","workspaceName":"Demo","conversationId":"c"}',
  );
  assert.deepEqual(saved, { workspace: { id: "w", token: "t", name: "Demo" }, conversationId: "c" });
});

test("what is written can be read back", () => {
  const workspace = { id: "w", token: "t", name: "Demo" };
  assert.deepEqual(parseSaved(serialize(workspace, null)), { workspace, conversationId: null });
});

test("nothing usable means no workspace, and broken text is an error for the caller", () => {
  assert.deepEqual(parseSaved(null), { workspace: null, conversationId: null });
  assert.deepEqual(parseSaved('{"workspaceId":"w"}'), { workspace: null, conversationId: null });
  assert.throws(() => parseSaved("{not json"));
});

test("the page still opens when the browser blocks storage", () => {
  const blocked = () => {
    throw new Error("The operation is insecure.");
  };
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: blocked, setItem: blocked, removeItem: blocked },
  });

  assert.deepEqual(load(), { workspace: null, conversationId: null });
  assert.doesNotThrow(() => save({ id: "w", token: "t", name: "Demo" }, null));
});
