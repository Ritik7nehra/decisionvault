import { useEffect, useRef } from "react";
import type { FormEvent, KeyboardEvent } from "react";

import type { Memory } from "../types.ts";
import { EmptyChat, Message, Typing } from "./Messages.tsx";
import type { ChatItem, EmptyKind } from "./Messages.tsx";

interface Props {
  items: ChatItem[];
  emptyKind: EmptyKind;
  typing: boolean;
  busy: boolean;
  conversationId: string | null;
  draft: string;
  focusSignal: number;
  offline: boolean;
  memories: Memory[];
  resolving: boolean;
  onDraft: (text: string) => void;
  onSuggest: (text: string) => void;
  onSend: (text: string) => void;
  onNewChat: () => void;
  onResolve: (memoryId: string, approve: boolean) => void;
  onShowTrace: () => void;
}

export function Chat(props: Props) {
  const { items, typing, busy, draft, focusSignal } = props;
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (items.length || typing) log.current?.scrollTo({ top: log.current.scrollHeight, behavior: "smooth" });
  }, [items.length, typing]);

  // Runs after the page has switched to the chat, so the box can take focus on a phone too.
  useEffect(() => {
    if (focusSignal) input.current?.focus();
  }, [focusSignal]);

  function submit(event: FormEvent) {
    event.preventDefault();
    props.onSend(draft);
  }

  function keyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      props.onSend(draft);
    }
  }

  return (
    <section className="card chat" aria-label="Chat">
      <div className="card-head">
        <div>
          <h2>Decision room</h2>
          <span className="subtle">
            {props.conversationId ? `chat ${props.conversationId.slice(0, 8)}` : "new chat"}
          </span>
        </div>
        <button className="button ghost" type="button" disabled={busy} onClick={props.onNewChat}>
          New chat
        </button>
      </div>
      <div className="messages" ref={log} aria-live="polite">
        {!items.length && !typing && <EmptyChat kind={props.emptyKind} onSuggest={props.onSuggest} />}
        {items.map((item) => (
          <Message
            key={item.key}
            item={item}
            memories={props.memories}
            resolving={props.resolving}
            onResolve={props.onResolve}
            onShowTrace={props.onShowTrace}
          />
        ))}
        {typing && <Typing />}
      </div>
      <form className="composer" id="chatForm" onSubmit={submit}>
        <label className="visually-hidden" htmlFor="messageInput">Message</label>
        <textarea
          id="messageInput"
          ref={input}
          maxLength={6000}
          rows={2}
          placeholder="We decided to... because..."
          required
          value={draft}
          onChange={(event) => props.onDraft(event.target.value)}
          onKeyDown={keyDown}
        />
        <button className="button primary" type="submit" disabled={busy}>Send</button>
        <p className="subtle">
          {props.offline
            ? "Offline keyword rules are active. Set AI_MODE=bedrock to use the models."
            : "Enter sends. Shift+Enter adds a line."}
        </p>
      </form>
    </section>
  );
}
