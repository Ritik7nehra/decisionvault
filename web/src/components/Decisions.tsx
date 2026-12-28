import { useEffect, useRef, useState } from "react";

import { NO_LINKS, filterMemories, replacementLinks, searchResults, statusCounts } from "../format.ts";
import type { StatusFilter } from "../format.ts";
import type { DataClass, FoundMemory, Memory } from "../types.ts";
import { MemoryCard } from "./MemoryCard.tsx";

const FILTERS: [StatusFilter, string][] = [
  ["all", "All"],
  ["active", "Active"],
  ["proposed", "Waiting"],
  ["superseded", "Replaced"],
  ["rejected", "Rejected"],
];

interface Props {
  memories: Memory[];
  error: string | null;
  status: StatusFilter;
  query: string;
  results: FoundMemory[] | null;
  resolving: boolean;
  onQuery: (query: string) => void;
  onSearch: () => void;
  onStatus: (status: StatusFilter) => void;
  onShowAll: () => void;
  onRefresh: () => void;
  onResolve: (memoryId: string, approve: boolean) => void;
  onClassify: (memoryId: string, dataClass: DataClass) => void;
}

export function Decisions(props: Props) {
  const { memories, results, query, status } = props;
  const list = useRef<HTMLDivElement>(null);
  const [flashId, setFlashId] = useState<string | null>(null);

  useEffect(() => {
    if (!flashId) return;
    list.current
      ?.querySelector(`[data-memory="${flashId}"]`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
    const timer = setTimeout(() => setFlashId(null), 1600);
    return () => clearTimeout(timer);
  }, [flashId]);

  // The target may be hidden by the current search or filter, so show everything first.
  function jump(memoryId: string) {
    props.onShowAll();
    setFlashId(memoryId);
  }

  const counts = statusCounts(memories);
  const links = replacementLinks(memories);
  const shown = results ? searchResults(results, memories) : filterMemories(memories, { status, query });

  return (
    <>
      <div className="search-row">
        <label className="visually-hidden" htmlFor="memorySearch">Search decisions</label>
        <input
          id="memorySearch"
          type="search"
          maxLength={500}
          placeholder="Search decisions"
          value={query}
          onChange={(event) => props.onQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing) {
              event.preventDefault();
              props.onSearch();
            }
          }}
        />
        <button className="icon-button" type="button" title="Refresh" aria-label="Refresh" onClick={props.onRefresh}>
          ↻
        </button>
      </div>
      <p className="subtle search-hint">Typing filters the list. Press Enter to search by meaning.</p>
      <div className="filters">
        {FILTERS.map(([key, label]) => {
          const selected = !results && status === key;
          return (
            <button
              key={key}
              type="button"
              className={`chip${selected ? " selected" : ""}`}
              aria-pressed={selected}
              onClick={() => props.onStatus(key)}
            >
              {label}
              <b>{counts[key]}</b>
            </button>
          );
        })}
      </div>
      {props.error && <p className="placeholder" role="alert">{props.error}</p>}
      <div className="memory-list" id="memoryList" ref={list}>
        {results && (
          <div className="results-head">
            <span>{shown.length ? "Best matches first" : "No decisions to search yet."}</span>
            <button type="button" className="link" onClick={props.onShowAll}>Back to all</button>
          </div>
        )}
        {!results && !shown.length && (
          <p className="placeholder">
            {memories.length
              ? "Nothing matches. Try another word or filter."
              : "No decisions yet. Record one in the chat and it appears here."}
          </p>
        )}
        {shown.map((memory) => (
          <MemoryCard
            key={memory.id}
            memory={memory}
            // A search match can be older than the records the page has loaded.
            links={links.get(memory.id) ?? NO_LINKS}
            flash={memory.id === flashId}
            resolving={props.resolving}
            onJump={jump}
            onResolve={props.onResolve}
            onClassify={props.onClassify}
          />
        ))}
      </div>
    </>
  );
}
