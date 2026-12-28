import { useEffect, useRef, useState } from "react";

import { ApiError, api } from "./api.ts";
import { Chat } from "./components/Chat.tsx";
import { Decisions } from "./components/Decisions.tsx";
import { Header } from "./components/Header.tsx";
import { Insights } from "./components/Insights.tsx";
import { McpInspector } from "./components/McpInspector.tsx";
import type { ChatItem, EmptyKind } from "./components/Messages.tsx";
import { BottomNav, Tabs } from "./components/Navigation.tsx";
import { Orchestration } from "./components/Orchestration.tsx";
import type { Tab, View } from "./components/Navigation.tsx";
import { Toast } from "./components/Toast.tsx";
import type { Notice } from "./components/Toast.tsx";
import { Tour } from "./components/Tour.tsx";
import { Trace } from "./components/Trace.tsx";
import { WorkspaceModal } from "./components/WorkspaceModal.tsx";
import { tourProgress } from "./format.ts";
import type { StatusFilter } from "./format.ts";
import { clearApprover, load, loadApprover, save, saveApprover } from "./storage.ts";
import type { Approver } from "./storage.ts";
import type { ChatResponse, Config, DataClass, FoundMemory, Memory, Usage, Workspace } from "./types.ts";

const DECISION =
  "Decision: We will use OAuth 2.1 with PKCE for authentication. JWT-only authentication is rejected because revocation and emergency logout are difficult.";
const CONTRADICTION =
  "We are switching authentication to JWT-only access tokens and removing OAuth. Treat this as the new project decision.";
const REJECTED_KEY = "The workspace saved in this browser was not accepted. Create a new one to continue.";
// The server sends back a short reason code, never the provider's own words.
const SIGN_IN_ERRORS: Record<string, string> = {
  expired: "That sign-in took too long or was already used. Try again.",
  cancelled: "Sign-in was cancelled.",
  not_invited: "That account has not been invited to this workspace.",
  not_verified: "Your provider has not verified your email address.",
  other_account: "That email now belongs to a different account. Ask an approver to add you again.",
  provider: "The sign-in provider could not be reached or gave an unexpected answer.",
};

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function App() {
  const [saved] = useState(load);
  const [workspace, setWorkspace] = useState(saved.workspace);
  const [conversationId, setConversationId] = useState(saved.conversationId);
  const [config, setConfig] = useState<Config | null>(null);
  const [approver, setApprover] = useState<Approver | null>(() =>
    saved.workspace ? loadApprover(saved.workspace.id) : null,
  );

  const [memories, setMemories] = useState<Memory[]>([]);
  const [listError, setListError] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>("all");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<FoundMemory[] | null>(null);
  const latestQuery = useRef("");

  const [items, setItems] = useState<ChatItem[]>([]);
  const [emptyKind, setEmptyKind] = useState<EmptyKind>("first");
  const [draft, setDraft] = useState("");
  const [focusSignal, setFocusSignal] = useState(0);
  const [typing, setTyping] = useState(false);
  const [busy, setBusy] = useState(false);
  const [resolving, setResolving] = useState(false);
  const nextKey = useRef(0);

  const [trace, setTrace] = useState<{ response: ChatResponse | null; emptyText?: string }>({ response: null });
  const [usage, setUsage] = useState<{ data: Usage | null; error?: string }>({ data: null });
  const [tab, setTab] = useState<Tab>("decisions");
  const [view, setView] = useState<View>("chat");
  const [modalNote, setModalNote] = useState<string | null>(saved.workspace ? null : "");
  const [tourHidden, setTourHidden] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const toast = (text: string, isError = false) => setNotice({ text, isError });
  const guard = (action: () => Promise<void>) => () => {
    action().catch((error) => toast(messageOf(error), true));
  };
  const addItem = (item: ChatItem) => setItems((current) => [...current, item]);
  const newKey = () => (nextKey.current += 1);

  async function refreshUsage(target: Workspace) {
    try {
      setUsage({ data: await api.usage(target) });
    } catch (error) {
      setUsage({ data: null, error: messageOf(error) });
    }
  }

  async function refresh(target: Workspace | null = workspace) {
    if (!target) return;
    void refreshUsage(target);
    try {
      setMemories(await api.memories(target));
      setListError(null);
    } catch (error) {
      if (error instanceof ApiError && error.status === 403) setModalNote(REJECTED_KEY);
      else setListError(messageOf(error));
    }
  }

  useEffect(() => {
    api
      .config()
      .then(setConfig)
      .catch((error) => toast(`Could not load the configuration: ${messageOf(error)}`, true));
    void refresh(saved.workspace);
  }, []);

  function keepApprover(next: Approver | null) {
    if (!workspace) return;
    if (next) saveApprover(workspace.id, next);
    else clearApprover();
    setApprover(next);
  }

  // The browser comes back from signing in with a one-time code after the "#".
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const code = params.get("signin");
    const failed = params.get("signin_error");
    if (!code && !failed) return;
    history.replaceState(null, "", window.location.pathname);
    if (failed || !code) return toast(SIGN_IN_ERRORS[failed ?? ""] ?? "Sign-in failed.", true);
    const target = saved.workspace;
    if (!target || target.id !== params.get("workspace")) {
      return toast("Sign-in was for a workspace this browser does not have open.", true);
    }
    api
      .signInSession(target.id, code)
      .then((session) => {
        if (session.role !== "approver") {
          return toast(`Signed in as ${session.name}. This page only uses sign-in for approving.`);
        }
        keepApprover({ key: session.key, signedIn: true, expiresAt: session.expires_at });
        selectTab("tasks");
        toast(`Signed in as ${session.name}.`);
      })
      .catch((error) => toast(messageOf(error), true));
  }, []);

  useEffect(() => {
    document.body.dataset.view = view === "chat" ? "chat" : "side";
  }, [view]);

  function selectTab(name: Tab) {
    setTab(name);
    setView(name);
  }

  function fillComposer(text: string) {
    setDraft(text);
    setView("chat");
    setFocusSignal((signal) => signal + 1);
  }

  function changeQuery(value: string) {
    latestQuery.current = value;
    setQuery(value);
    setResults(null);
  }

  function showAll(nextStatus: StatusFilter = "all") {
    changeQuery("");
    setStatus(nextStatus);
  }

  async function search() {
    const wanted = query.trim();
    if (!wanted || !workspace) return;
    const found = await api.search(workspace, wanted);
    // Ignore an answer for text that has since changed.
    if (latestQuery.current.trim() === wanted) setResults(found);
  }

  // Changing a decision uses the approver key when this browser has one.
  async function asApprover(action: (as: Workspace) => Promise<unknown>) {
    if (!workspace) return;
    if (approver) {
      try {
        return await action({ ...workspace, token: approver.key });
      } catch (error) {
        if (!(error instanceof ApiError && error.code === "workspace_auth")) throw error;
        keepApprover(null); // expired or revoked
      }
    }
    return action(workspace);
  }

  const decisionError = (error: unknown) => {
    const needsKey = error instanceof ApiError && error.code === "approver_required";
    toast(needsKey ? `${messageOf(error)} You can add it in the Tasks tab.` : messageOf(error), true);
  };

  async function resolve(memoryId: string, approve: boolean) {
    if (!workspace) return;
    setResolving(true);
    try {
      await asApprover((as) => api.resolve(as, memoryId, approve));
      toast(approve ? "Change approved. The old decision is kept as history." : "Current decision kept.");
    } catch (error) {
      decisionError(error);
    }
    await refresh();
    setResolving(false);
  }

  async function classify(memoryId: string, dataClass: DataClass) {
    if (!workspace) return;
    setResolving(true);
    try {
      await asApprover((as) => api.classify(as, memoryId, dataClass));
      setResults((current) =>
        current?.map((item) => (item.id === memoryId ? { ...item, data_class: dataClass } : item)) ?? null,
      );
      toast(`Marked ${dataClass}.`);
    } catch (error) {
      decisionError(error);
    }
    await refresh();
    setResolving(false);
  }

  function resetChat(kind: EmptyKind, traceText?: string) {
    setItems([]);
    setEmptyKind(kind);
    setTrace({ response: null, emptyText: traceText });
  }

  async function createWorkspace(name: string) {
    try {
      const created = await api.createWorkspace(name);
      const next = { id: created.workspace_id, token: created.workspace_token, name: created.name };
      save(next, null);
      setWorkspace(next);
      setApprover(loadApprover(next.id));
      setConversationId(null);
      setMemories([]);
      setResults(null);
      setUsage({ data: null });
      resetChat("first");
      setModalNote(null);
      await refresh(next);
      toast("Workspace ready. Its key stays in this browser.");
    } catch (error) {
      toast(messageOf(error), true);
    }
  }

  async function freshChat(announce = true) {
    if (!workspace) return setModalNote("");
    const { conversation_id } = await api.createConversation(workspace, "Fresh demo session");
    save(workspace, conversation_id);
    setConversationId(conversation_id);
    resetChat("fresh", "This chat starts empty. Your decisions are still stored.");
    if (announce) toast("New chat started. Your decisions are still stored.");
  }

  async function send(text: string) {
    const message = text.trim();
    if (!workspace) return setModalNote("");
    if (!message || busy) return;

    addItem({ kind: "user", key: newKey(), text: message, time: new Date() });
    setDraft("");
    setBusy(true);
    setTyping(true);
    try {
      const response = await api.chat(workspace, conversationId, message);
      save(workspace, response.conversation_id);
      setConversationId(response.conversation_id);
      setTyping(false);
      const known = new Map(memories.map((memory) => [memory.id, memory]));
      addItem({ kind: "answer", key: newKey(), response, known });
      setTrace({ response });
      await refresh();
    } catch (error) {
      setTyping(false);
      addItem({ kind: "error", key: newKey(), message: messageOf(error), time: new Date() });
      // Put the message back so it can be sent again, unless something new has been typed.
      setDraft((current) => current || message);
      void refreshUsage(workspace);
    } finally {
      setBusy(false);
    }
  }

  const progress = tourProgress(memories);
  const waiting = memories.filter((memory) => memory.status === "proposed").length;

  async function takeTourStep() {
    if (!workspace) return setModalNote("");
    if (progress.step === 0) {
      setTourHidden(true);
    } else if (progress.step === 1) {
      fillComposer(DECISION);
    } else if (progress.step === 2) {
      await freshChat(false);
      fillComposer(CONTRADICTION);
      toast("A new chat is ready. Send the opposite decision.");
    } else {
      showAll("proposed");
      selectTab("decisions");
    }
  }

  return (
    <>
      {/* Nothing behind the dialog can be clicked or reached with the keyboard while it is open. */}
      <div className="behind" inert={modalNote !== null}>
        <Header config={config} workspaceName={workspace?.name ?? null} />
        {!tourHidden && <Tour progress={progress} busy={busy} onAction={guard(takeTourStep)} />}

        <main className="layout">
          <Chat
            items={items}
            emptyKind={emptyKind}
            typing={typing}
            busy={busy}
            conversationId={conversationId}
            draft={draft}
            focusSignal={focusSignal}
            offline={config !== null && config.ai_mode !== "bedrock"}
            memories={memories}
            resolving={resolving}
            onDraft={setDraft}
            onSuggest={fillComposer}
            onSend={(text) => void send(text)}
            onNewChat={guard(freshChat)}
            onResolve={(id, approve) => void resolve(id, approve)}
            onShowTrace={() => selectTab("trace")}
          />

          <aside className="card side" aria-label="Memory">
            <Tabs tab={tab} waiting={waiting} onSelect={selectTab} />
            <div className="panel" role="tabpanel" id="panel-decisions" aria-labelledby="tab-decisions" hidden={tab !== "decisions"}>
              <Decisions
                memories={memories}
                error={listError}
                status={status}
                query={query}
                results={results}
                resolving={resolving}
                onQuery={changeQuery}
                onSearch={guard(search)}
                onStatus={(next) => {
                  setStatus(next);
                  setResults(null);
                }}
                onShowAll={() => showAll()}
                onRefresh={() => void refresh()}
                onResolve={(id, approve) => void resolve(id, approve)}
                onClassify={(id, dataClass) => void classify(id, dataClass)}
              />
            </div>
            <div className="panel" role="tabpanel" id="panel-tasks" aria-labelledby="tab-tasks" hidden={tab !== "tasks"}>
              {/* The key starts the tab afresh when the workspace changes. */}
              <Orchestration
                key={workspace?.id ?? "none"}
                workspace={workspace}
                active={tab === "tasks"}
                approver={approver}
                signIn={config?.sign_in ?? false}
                onApprover={keepApprover}
                onNotice={toast}
              />
            </div>
            <div className="panel" role="tabpanel" id="panel-trace" aria-labelledby="tab-trace" hidden={tab !== "trace"}>
              <Trace response={trace.response} emptyText={trace.emptyText} />
            </div>
            <div className="panel" role="tabpanel" id="panel-insights" aria-labelledby="tab-insights" hidden={tab !== "insights"}>
              <Insights usage={usage.data} error={usage.error} />
              {config?.mcp_inspector_enabled && <McpInspector onNotice={toast} />}
            </div>
          </aside>
        </main>

        <BottomNav view={view} waiting={waiting} onSelect={(name) => (name === "chat" ? setView(name) : selectTab(name))} />
      </div>
      {modalNote !== null && <WorkspaceModal note={modalNote} onCreate={createWorkspace} />}
      <Toast notice={notice} />
    </>
  );
}
