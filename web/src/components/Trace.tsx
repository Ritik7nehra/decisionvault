import { percent } from "../format.ts";
import type { ChatResponse } from "../types.ts";

interface Props {
  response: ChatResponse | null;
  emptyText?: string;
}

export function Trace({ response, emptyText }: Props) {
  if (!response) {
    return <p className="placeholder">{emptyText ?? "Send a message to see what the agent looked at and did."}</p>;
  }
  return (
    <>
      <h4>What the agent did</h4>
      <ol className="steps">
        {response.actions.map((action) => (
          <li key={action} className={action.toLowerCase().includes("conflict") ? "alert" : ""}>{action}</li>
        ))}
      </ol>
      <h4>Memories it compared</h4>
      {response.retrieved_memories.map((memory) => (
        <article key={memory.id} className="match">
          <div className="match-head">
            <strong>{memory.label} · {memory.subject}</strong>
            <span>{percent(memory.similarity)}% match</span>
          </div>
          <div className="meter"><i style={{ width: `${percent(memory.similarity)}%` }} /></div>
          <p>{memory.content}</p>
        </article>
      ))}
      {!response.retrieved_memories.length && (
        <p className="placeholder">Nothing was stored yet, so there was nothing to compare.</p>
      )}
    </>
  );
}
