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

// The approver key is kept apart from the workspace token, and only for its own workspace.
export const APPROVER_KEY = "decisionvault.approver.v1";

export interface Approver {
  key: string;
  signedIn: boolean;
  /** Known for a sign-in session; a pasted or generated key is checked by the server. */
  expiresAt: string | null;
}

export function loadApprover(workspaceId: string): Approver | null {
  try {
    const value = JSON.parse(localStorage.getItem(APPROVER_KEY) || "null");
    if (value?.workspaceId !== workspaceId || !value.key) return null;
    if (value.expiresAt && Date.parse(value.expiresAt) <= Date.now()) return null;
    return { key: value.key, signedIn: Boolean(value.signedIn), expiresAt: value.expiresAt ?? null };
  } catch {
    return null;
  }
}

export function saveApprover(workspaceId: string, approver: Approver): void {
  try {
    localStorage.setItem(APPROVER_KEY, JSON.stringify({ workspaceId, ...approver }));
  } catch {
    // Storage can be unavailable; the key then lasts until the page closes.
  }
}

export function clearApprover(): void {
  try {
    localStorage.removeItem(APPROVER_KEY);
  } catch {
    // Nothing was stored.
  }
}
