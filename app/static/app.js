const storageKey = "decisionvault.workspace.v1";
const state = {
  workspaceId: null,
  workspaceToken: null,
  workspaceName: null,
  conversationId: null,
  config: null,
  busy: false,
};

const el = (id) => document.getElementById(id);
const messages = el("messages");
const memoryList = el("memoryList");
const tracePanel = el("tracePanel");
const messageInput = el("messageInput");
const sendButton = el("sendButton");
const sessionId = el("sessionId");
const workspaceModal = el("workspaceModal");
const toast = el("toast");

function loadWorkspace() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
    if (saved?.workspaceId && saved?.workspaceToken) {
      state.workspaceId = saved.workspaceId;
      state.workspaceToken = saved.workspaceToken;
      state.workspaceName = saved.workspaceName || "Workspace";
      state.conversationId = saved.conversationId || null;
      workspaceModal.classList.add("hidden");
      updateSessionLabel();
    }
  } catch (_) {
    localStorage.removeItem(storageKey);
  }
}

function saveWorkspace() {
  localStorage.setItem(storageKey, JSON.stringify({
    workspaceId: state.workspaceId,
    workspaceToken: state.workspaceToken,
    workspaceName: state.workspaceName,
    conversationId: state.conversationId,
  }));
}

function updateSessionLabel() {
  sessionId.textContent = state.conversationId
    ? `session ${state.conversationId.slice(0, 8)}`
    : "fresh session";
}

async function fetchJson(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  let payload = null;
  try { payload = await response.json(); } catch (_) { payload = {}; }
  if (!response.ok) {
    const detail = payload.detail || payload.hint || `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return payload;
}

function showToast(message, isError = false) {
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove("show"), 3500);
}

function setBusy(busy) {
  state.busy = busy;
  sendButton.disabled = busy;
  el("newSessionButton").disabled = busy;
  el("demoStepOne").disabled = busy;
  el("demoStepTwo").disabled = busy;
  sendButton.textContent = busy ? "Thinking..." : "Send to agent";
}

function clearEmpty() {
  messages.querySelector(".empty-state")?.remove();
}

function addMessage(role, text, options = {}) {
  clearEmpty();
  const wrapper = document.createElement("article");
  wrapper.className = `message ${role}${options.conflict ? " conflict" : ""}`;
  if (options.id) wrapper.id = options.id;

  const label = document.createElement("div");
  label.className = "message-label";
  label.textContent = role === "user" ? "You" : "DecisionVault";

  const bubble = document.createElement("div");
  bubble.className = `message-bubble${options.typing ? " typing" : ""}`;
  bubble.textContent = text;

  const meta = document.createElement("div");
  meta.className = "message-meta";
  meta.textContent = options.meta || new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  wrapper.append(label, bubble, meta);
  messages.appendChild(wrapper);
  messages.scrollTop = messages.scrollHeight;
  return wrapper;
}

function memoryCard(memory, byId = new Map()) {
  const card = document.createElement("article");
  card.className = `memory-card ${memory.status}`;

  const head = document.createElement("div");
  head.className = "memory-card-head";
  const type = document.createElement("span");
  type.className = "memory-type";
  type.textContent = memory.memory_type;
  const status = document.createElement("span");
  status.className = `memory-status ${memory.status}`;
  status.textContent = memory.status;
  head.append(type, status);

  const title = document.createElement("h3");
  title.textContent = memory.subject;
  const content = document.createElement("p");
  content.textContent = memory.content;

  const footer = document.createElement("div");
  footer.className = "memory-footer";
  const stance = document.createElement("span");
  stance.textContent = `${memory.stance} · importance ${memory.importance}/5`;
  const date = document.createElement("span");
  date.textContent = new Date(memory.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  footer.append(stance, date);

  card.append(head, title, content, footer);
  if (memory.status === "proposed") card.append(...proposalControls(memory, byId));
  return card;
}

function proposalControls(memory, byId) {
  const replaced = document.createElement("p");
  replaced.className = "memory-replaces";
  replaced.textContent = memory.replaces_memory_ids
    .map((id) => `Would replace: ${byId.get(id)?.content || id.slice(0, 8)}`)
    .join(" ");

  const actions = document.createElement("div");
  actions.className = "memory-actions";
  [["Approve replacement", true, "primary"], ["Keep current decision", false, "secondary"]]
    .forEach(([label, approve, style]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `button ${style}`;
      button.textContent = label;
      button.addEventListener("click", () => resolveProposal(memory.id, approve, actions));
      actions.appendChild(button);
    });
  return [replaced, actions];
}

async function resolveProposal(memoryId, approve, actions) {
  actions.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  try {
    await fetchJson("/api/memories/resolve", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.workspaceId,
        workspace_token: state.workspaceToken,
        memory_id: memoryId,
        approve,
      }),
    });
    showToast(approve ? "Replacement applied." : "Current decision kept.");
  } catch (error) {
    showToast(error.message, true);
  }
  await refreshMemories();
}

function duration(ms) {
  if (ms === null) return "–";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
}

function dollars(amount) {
  return amount > 0 && amount < 0.0001 ? "under $0.0001" : `$${amount.toFixed(4)}`;
}

async function refreshUsage() {
  if (!state.workspaceId) return;
  const panel = el("usagePanel");
  const note = document.createElement("p");
  note.className = "muted";
  try {
    const usage = await fetchJson("/api/usage", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.workspaceId,
        workspace_token: state.workspaceToken,
      }),
    });
    if (!usage.turns) {
      note.textContent = "No measured chat turns in the last 24 hours.";
      panel.replaceChildren(note);
      return;
    }
    const failed = usage.failed_turns ? ` (${usage.failed_turns} failed)` : "";
    const rows = [
      ["Chat turns", `${usage.turns}${failed}`],
      ["Median response", duration(usage.median_latency_ms)],
      ["95th percentile", duration(usage.p95_latency_ms)],
      ["Average model call", duration(usage.avg_plan_ms)],
      ["Average vector search", duration(usage.avg_search_ms)],
      ["Tokens in / out", `${usage.input_tokens.toLocaleString()} / ${usage.output_tokens.toLocaleString()}`],
      ["Estimated model cost", dollars(usage.estimated_model_cost_usd)],
    ];
    const list = document.createElement("dl");
    rows.forEach(([label, value]) => {
      const term = document.createElement("dt");
      term.textContent = label;
      const detail = document.createElement("dd");
      detail.textContent = value;
      list.append(term, detail);
    });
    note.textContent = "This workspace only. Cost covers model tokens, not hosting or the database.";
    panel.replaceChildren(list, note);
  } catch (error) {
    note.textContent = error.message;
    panel.replaceChildren(note);
  }
}

async function refreshMemories() {
  if (!state.workspaceId) return;
  refreshUsage();
  try {
    const memoriesData = await fetchJson("/api/memories/list", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.workspaceId,
        workspace_token: state.workspaceToken,
        limit: 80,
      }),
    });
    memoryList.replaceChildren();
    if (!memoriesData.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No durable memories yet. Record a project decision in chat.";
      memoryList.appendChild(p);
      return;
    }
    const byId = new Map(memoriesData.map((memory) => [memory.id, memory]));
    memoriesData.forEach((memory) => memoryList.appendChild(memoryCard(memory, byId)));
  } catch (error) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = error.message;
    memoryList.replaceChildren(p);
  }
}

function renderTrace(response) {
  tracePanel.replaceChildren();
  const actions = document.createElement("div");
  actions.className = "trace-actions";
  response.actions.forEach((action) => {
    const row = document.createElement("div");
    row.className = `trace-action${action.toLowerCase().includes("conflict") ? " conflict" : ""}`;
    row.textContent = action;
    actions.appendChild(row);
  });
  tracePanel.appendChild(actions);

  response.retrieved_memories.forEach((memory) => {
    const card = document.createElement("article");
    card.className = "retrieved-card";
    const head = document.createElement("div");
    head.className = "retrieved-head";
    const label = document.createElement("strong");
    label.textContent = `${memory.label} · ${memory.subject}`;
    const similarity = document.createElement("span");
    similarity.className = "similarity";
    const percent = Math.max(-100, Math.min(100, memory.similarity * 100));
    similarity.textContent = `${percent.toFixed(1)}% semantic match`;
    head.append(label, similarity);
    const content = document.createElement("p");
    content.textContent = memory.content;
    card.append(head, content);
    tracePanel.appendChild(card);
  });
}

async function createWorkspace(name) {
  const workspace = await fetchJson("/api/workspaces", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
  state.workspaceId = workspace.workspace_id;
  state.workspaceToken = workspace.workspace_token;
  state.workspaceName = workspace.name;
  state.conversationId = null;
  saveWorkspace();
  workspaceModal.classList.add("hidden");
  updateSessionLabel();
  await refreshMemories();
  showToast("Workspace created. The access token is stored only in this browser.");
}

async function startFreshSession(showNotice = true) {
  if (!state.workspaceId) {
    workspaceModal.classList.remove("hidden");
    return;
  }
  const result = await fetchJson("/api/conversations", {
    method: "POST",
    body: JSON.stringify({
      workspace_id: state.workspaceId,
      workspace_token: state.workspaceToken,
      label: "Fresh demo session",
    }),
  });
  state.conversationId = result.conversation_id;
  saveWorkspace();
  updateSessionLabel();
  messages.replaceChildren();
  const notice = document.createElement("div");
  notice.className = "empty-state";
  notice.innerHTML = "<div class=\"empty-icon\">↻</div><h3>Fresh conversation, same durable memory.</h3><p>No chat messages were copied into this session. Ask about an earlier decision to prove recall.</p>";
  messages.appendChild(notice);
  tracePanel.innerHTML = '<p class="muted">This session begins with no conversational context. CockroachDB memory remains available.</p>';
  if (showNotice) showToast("Fresh session started. Durable memory was not cleared.");
}

async function sendMessage(text) {
  if (!state.workspaceId) {
    workspaceModal.classList.remove("hidden");
    return;
  }
  if (!text.trim() || state.busy) return;

  addMessage("user", text.trim());
  messageInput.value = "";
  setBusy(true);
  const typing = addMessage("assistant", "Retrieving durable memory, then planning an action...", { typing: true, id: "typingMessage" });

  try {
    const response = await fetchJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.workspaceId,
        workspace_token: state.workspaceToken,
        conversation_id: state.conversationId,
        message: text.trim(),
      }),
    });
    typing.remove();
    state.conversationId = response.conversation_id;
    saveWorkspace();
    updateSessionLabel();
    addMessage("assistant", response.answer, {
      conflict: response.conflict_detected,
      meta: `${response.model_id} · ${response.latency_ms} ms`,
    });
    renderTrace(response);
    await refreshMemories();
  } catch (error) {
    typing.remove();
    refreshUsage();
    addMessage("assistant", `I could not complete this turn: ${error.message}`, { conflict: true });
    showToast(error.message, true);
  } finally {
    setBusy(false);
    messageInput.focus();
  }
}

async function loadConfig() {
  try {
    state.config = await fetchJson("/api/config");
    const row = el("statusRow");
    row.replaceChildren();
    const statuses = [
      [state.config.database_configured, "CockroachDB SQL"],
      [state.config.ai_mode === "bedrock", `Bedrock · ${state.config.aws_region}`],
      ...(state.config.mcp_inspector_enabled ? [[state.config.mcp_configured, "Managed MCP"]] : []),
      [true, `VECTOR(${state.config.embedding_dimension})`],
    ];
    statuses.forEach(([ok, label]) => {
      const pill = document.createElement("span");
      pill.className = `status-pill ${ok ? "ok" : "warn"}`;
      pill.textContent = `${ok ? "●" : "○"} ${label}`;
      row.appendChild(pill);
    });
    if (!state.config.mcp_inspector_enabled) {
      document.querySelector(".mcp-card").hidden = true;
    }
    if (state.config.ai_mode !== "bedrock") {
      el("composerHint").textContent = "Offline keyword rules are active. Set AI_MODE=bedrock to use the models.";
    }
  } catch (error) {
    showToast(`Could not load configuration: ${error.message}`, true);
  }
}

async function inspectMcp() {
  const button = el("inspectMcp");
  const output = el("mcpOutput");
  button.disabled = true;
  button.textContent = "Calling Managed MCP...";
  output.hidden = false;
  output.textContent = "Connecting to https://cockroachlabs.cloud/mcp ...";
  try {
    const result = await fetchJson("/api/mcp/inspect");
    output.textContent = JSON.stringify(result, null, 2);
    const verified = result.configured && result.errors.length === 0;
    const message = verified
      ? "Managed MCP verified against the live cluster."
      : result.configured
        ? "Managed MCP connected, but one or more checks failed."
        : "Managed MCP needs configuration.";
    showToast(message, !verified);
  } catch (error) {
    output.textContent = error.message;
    showToast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "Verify Managed MCP";
  }
}

el("workspaceForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = el("createWorkspaceButton");
  button.disabled = true;
  try {
    await createWorkspace(el("workspaceName").value.trim() || "Demo Workspace");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
});

el("chatForm").addEventListener("submit", (event) => {
  event.preventDefault();
  sendMessage(messageInput.value);
});

messageInput.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
    event.preventDefault();
    el("chatForm").requestSubmit();
  }
});

el("newSessionButton").addEventListener("click", async () => {
  try {
    await startFreshSession();
  } catch (error) {
    showToast(error.message, true);
  }
});
el("refreshMemories").addEventListener("click", refreshMemories);
el("inspectMcp").addEventListener("click", inspectMcp);

el("demoStepOne").addEventListener("click", () => {
  messageInput.value = "Decision: We will use OAuth 2.1 with PKCE for authentication. JWT-only authentication is rejected because revocation and emergency logout are difficult.";
  messageInput.focus();
});

el("demoStepTwo").addEventListener("click", async () => {
  try {
    await startFreshSession(false);
    messageInput.value = "We are switching authentication to JWT-only access tokens and removing OAuth. Treat this as the new project decision.";
    messageInput.focus();
    showToast("Fresh session ready. Send the contradictory decision.");
  } catch (error) {
    showToast(error.message, true);
  }
});

async function init() {
  loadWorkspace();
  await loadConfig();
  if (state.workspaceId) await refreshMemories();
  else workspaceModal.classList.remove("hidden");
}

init();
