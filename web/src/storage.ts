// What this browser remembers. The key and field names are unchanged from earlier versions of
// the page, so visitors keep the workspace they already made.

import type { Workspace } from "./types.ts";

export const STORAGE_KEY = "decisionvault.workspace.v1";

export interface Saved {
  workspace: Workspace | null;
  conversationId: string | null;
}

export function parseSaved(text: string | null): Saved {
  const value = JSON.parse(text || "null");
  if (!value?.workspaceId || !value?.workspaceToken) {
    return { workspace: null, conversationId: null };
  }
  return {
    workspace: {
      id: value.workspaceId,
      token: value.workspaceToken,
      name: value.workspaceName || "Workspace",
    },
    conversationId: value.conversationId || null,
  };
}

export function serialize(workspace: Workspace, conversationId: string | null): string {
  return JSON.stringify({
    workspaceId: workspace.id,
    workspaceToken: workspace.token,
    workspaceName: workspace.name,
    conversationId,
  });
}

export function load(): Saved {
  try {
    return parseSaved(localStorage.getItem(STORAGE_KEY));
  } catch {
    try {
      localStorage.removeItem(STORAGE_KEY); // unreadable, so forget it
    } catch {
      // Storage is blocked altogether. The page must still open.
    }
    return { workspace: null, conversationId: null };
  }
}

export function save(workspace: Workspace, conversationId: string | null): void {
  try {
    localStorage.setItem(STORAGE_KEY, serialize(workspace, conversationId));
  } catch {
    // Storage can be unavailable; the workspace then lasts until the page closes.
  }
}
