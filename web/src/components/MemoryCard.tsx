import { STATUS_LABELS, TYPE_LABELS, matchReasons, shortDate } from "../format.ts";
import type { Links } from "../format.ts";
import type { FoundMemory, Memory } from "../types.ts";
import { Icon } from "./Icon.tsx";

interface Props {
  memory: Memory | FoundMemory;
  links: Links;
  flash: boolean;
  resolving: boolean;
  onJump: (memoryId: string) => void;
  onResolve: (memoryId: string, approve: boolean) => void;
}

export function MemoryCard({ memory, links, flash, resolving, onJump, onResolve }: Props) {
  const jump = (label: string, target: Memory) => (
    <button type="button" className="link" onClick={() => onJump(target.id)}>{label}</button>
  );

  return (
    <article className={`memory ${memory.status}${flash ? " flash" : ""}`} data-memory={memory.id}>
      <div className="memory-head">
        <span className="type">{TYPE_LABELS[memory.memory_type] ?? memory.memory_type}</span>
        <span className={`status ${memory.status}`}>{STATUS_LABELS[memory.status] ?? memory.status}</span>
      </div>
      {"matched_by" in memory && (
        <div className="why">
          {matchReasons(memory).map((reason) => (
            <span key={reason.kind} className={reason.kind}>{reason.label}</span>
          ))}
        </div>
      )}
      <h3>{memory.subject}</h3>
      <p>{memory.content}</p>
      {links.wouldReplace.length > 0 && (
        <div className="would-replace">
          <span>Would replace</span>
          {links.wouldReplace.map((old) => <p key={old.id}>{old.content}</p>)}
        </div>
      )}
      {links.replacedBy && (
        <div className="history">
          <Icon name="arrow" />
          {jump("See what replaced this", links.replacedBy)}
        </div>
      )}
      {links.replaces.map((old) => (
        <div key={old.id} className="history">
          <Icon name="clock" />
          {jump(`Replaced: ${old.subject}`, old)}
        </div>
      ))}
      <div className="memory-foot">
        <span className="importance" title={`Importance ${memory.importance} of 5`}>
          {[1, 2, 3, 4, 5].map((level) => (
            <i key={level} className={level <= memory.importance ? "on" : ""} />
          ))}
        </span>
        <span>{shortDate(memory.created_at)}</span>
      </div>
      {memory.status === "proposed" && (
        <div className="resolve">
          <button type="button" className="button primary" disabled={resolving} onClick={() => onResolve(memory.id, true)}>
            Approve change
          </button>
          <button type="button" className="button ghost" disabled={resolving} onClick={() => onResolve(memory.id, false)}>
            Keep current
          </button>
        </div>
      )}
    </article>
  );
}
