// The side panel's tabs on a wide screen, and the bottom bar on a phone.

import { useRef } from "react";

export const TABS = ["decisions", "tasks", "trace", "insights"] as const;
export type Tab = (typeof TABS)[number];
export type View = "chat" | Tab;

const LABELS: Record<View, string> = { chat: "Chat", decisions: "Decisions", tasks: "Tasks", trace: "Trace", insights: "Insights" };

function Waiting({ count }: { count: number }) {
  return count ? <span className="waiting-badge">{count}</span> : null;
}

export function Tabs({ tab, waiting, onSelect }: { tab: Tab; waiting: number; onSelect: (tab: Tab) => void }) {
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  function move(index: number, key: string) {
    const step = key === "ArrowRight" ? 1 : key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    const next = (index + step + TABS.length) % TABS.length;
    onSelect(TABS[next]!);
    buttons.current[next]?.focus();
  }

  return (
    <div className="tabs" role="tablist" aria-label="Memory views">
      {TABS.map((name, index) => (
        <button
          key={name}
          ref={(button) => {
            buttons.current[index] = button;
          }}
          type="button"
          role="tab"
          id={`tab-${name}`}
          aria-controls={`panel-${name}`}
          aria-selected={tab === name}
          tabIndex={tab === name ? 0 : -1}
          onClick={() => onSelect(name)}
          onKeyDown={(event) => move(index, event.key)}
        >
          {LABELS[name]} {name === "decisions" && <Waiting count={waiting} />}
        </button>
      ))}
    </div>
  );
}

export function BottomNav({ view, waiting, onSelect }: { view: View; waiting: number; onSelect: (view: View) => void }) {
  return (
    <nav className="bottom-nav" aria-label="Views">
      {(["chat", ...TABS] as View[]).map((name) => (
        <button key={name} type="button" className={view === name ? "selected" : ""} onClick={() => onSelect(name)}>
          {LABELS[name]} {name === "decisions" && <Waiting count={waiting} />}
        </button>
      ))}
    </nav>
  );
}
