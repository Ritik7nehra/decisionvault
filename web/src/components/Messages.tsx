// What appears in the chat log. React escapes all text, so nothing here is read as HTML.

import { useEffect, useState } from "react";

import { clockTime, duration, modelName } from "../format.ts";
import type { ChatResponse, Memory } from "../types.ts";
import { Icon } from "./Icon.tsx";

export type ChatItem =
  | { kind: "user"; key: number; text: string; time: Date }
  | { kind: "answer"; key: number; response: ChatResponse; known: Map<string, Memory> }
  | { kind: "error"; key: number; message: string; time: Date };

const SUGGESTIONS = {
  first: [
    "Decision: We will use PostgreSQL for billing data.",
    "Constraint: Customer data must stay in the EU.",
  ],
  fresh: ["What did we decide about authentication?", "What rules do we have for deployment?"],
};

export type EmptyKind = keyof typeof SUGGESTIONS;

export function EmptyChat({ kind, onSuggest }: { kind: EmptyKind; onSuggest: (text: string) => void }) {
  const fresh = kind === "fresh";
  return (
    <div className="empty">
      <div className="empty-badge"><Icon name="sparkle" /></div>
      <h3>{fresh ? "New chat, same memory." : "Your team's decisions, remembered."}</h3>
      <p>
        {fresh
          ? "No messages were copied into this chat. Ask about an earlier decision to see it recalled."
          : "Tell the agent what you decided and why. Later, it warns you when a new plan goes against it."}
      </p>
      <div className="suggestions">
        {SUGGESTIONS[kind].map((text) => (
          <button key={text} type="button" className="suggestion" onClick={() => onSuggest(text)}>
            {text}
            <Icon name="arrow" />
          </button>
        ))}
      </div>
    </div>
  );
}

export function Typing() {
  const [label, setLabel] = useState("Searching your team's memory");
  useEffect(() => {
    const timer = setTimeout(() => setLabel("Asking the model to compare them"), 900);
    return () => clearTimeout(timer);
  }, []);
  return (
    <article className="message agent">
      <div className="bubble typing">
        <span className="dots"><i /><i /><i /></span>
        <span>{label}</span>
      </div>
    </article>
  );
}

interface Resolution {
  memories: Memory[];
  resolving: boolean;
  onResolve: (memoryId: string, approve: boolean) => void;
}

function Column({ title, kind, items }: { title: string; kind: string; items: { id: string; content: string }[] }) {
  return (
    <div className={`compare-column ${kind}`}>
      <span className="compare-title">{title}</span>
      {items.map((item) => <p key={item.id}>{item.content}</p>)}
    </div>
  );
}

// Buttons while the proposal waits; afterwards, what happened to it.
function Outcome({ proposalId, memories, resolving, onResolve }: Resolution & { proposalId: string }) {
  const stored = memories.find((memory) => memory.id === proposalId);
  if (stored && stored.status !== "proposed") {
    const approved = stored.status !== "rejected";
    return (
      <div className="resolve">
        <span className={`outcome ${approved ? "approved" : "kept"}`}>
          <Icon name={approved ? "check" : "close"} />
          {approved ? "Approved. The new decision is in force." : "Kept the current decision."}
        </span>
      </div>
    );
  }
  return (
    <div className="resolve">
      <button type="button" className="button primary" disabled={resolving} onClick={() => onResolve(proposalId, true)}>
        Approve change
      </button>
      <button type="button" className="button ghost" disabled={resolving} onClick={() => onResolve(proposalId, false)}>
        Keep current
      </button>
    </div>
  );
}

// The side-by-side card under an answer that found a conflict.
export function ConflictCard({
  response,
  known,
  ...resolution
}: Resolution & { response: ChatResponse; known: Map<string, Memory> }) {
  const proposal = response.memory_write?.status === "proposed" ? response.memory_write : null;
  const ids = proposal ? proposal.replaces_memory_ids : response.conflicting_memory_ids;
  const current = ids.flatMap(
    (id) => response.retrieved_memories.find((memory) => memory.id === id) ?? known.get(id) ?? [],
  );

  return (
    <div className="conflict-card">
      <div className="conflict-head">
        <Icon name="alert" />
        <strong>This goes against an earlier decision</strong>
      </div>
      <div className="compare">
        <Column title="Current decision" kind="current" items={current} />
        {proposal && <Column title="Proposed change" kind="proposed" items={[proposal]} />}
      </div>
      {proposal ? (
        <Outcome proposalId={proposal.id} {...resolution} />
      ) : (
        <p className="conflict-note">Nothing was saved. To change it, say that you are replacing it.</p>
      )}
    </div>
  );
}

export function Message({
  item,
  onShowTrace,
  ...resolution
}: Resolution & { item: ChatItem; onShowTrace: () => void }) {
  if (item.kind === "user") {
    return (
      <article className="message user">
        <div className="bubble">{item.text}</div>
        <div className="meta">You · {clockTime(item.time)}</div>
      </article>
    );
  }
  if (item.kind === "error") {
    return (
      <article className="message agent error">
        <div className="bubble">I could not finish that: {item.message}</div>
        <div className="meta">DecisionVault · {clockTime(item.time)}</div>
      </article>
    );
  }
  const { response, known } = item;
  const used = response.retrieved_memories.length;
  return (
    <article className={`message agent${response.conflict_detected ? " conflict" : ""}`}>
      <div className="bubble">{response.answer}</div>
      {response.conflict_detected && <ConflictCard response={response} known={known} {...resolution} />}
      {response.memory_write?.status === "active" && (
        <div className="saved">
          <Icon name="check" />
          Saved as a {response.memory_write.memory_type}
        </div>
      )}
      <div className="meta">
        DecisionVault · {modelName(response.model_id)} · {duration(response.latency_ms)} ·{" "}
        <button type="button" className="link" onClick={onShowTrace}>
          {used} {used === 1 ? "memory" : "memories"} used
        </button>
      </div>
    </article>
  );
}
