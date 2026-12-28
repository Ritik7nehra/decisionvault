import type { tourProgress } from "../format.ts";

const STEPS = [
  ["Record", " a decision and why"],
  ["Contradict", " it in a new chat"],
  ["You decide", " what happens"],
] as const;

const ACTIONS = ["Hide the tour", "Record a decision", "Contradict it", "Review the change"] as const;

interface Props {
  progress: ReturnType<typeof tourProgress>;
  busy: boolean;
  onAction: () => void;
}

export function Tour({ progress, busy, onAction }: Props) {
  const done = [progress.recorded, progress.contradicted, progress.decided];
  return (
    <section className="tour" aria-label="Guided tour">
      <ol>
        {STEPS.map(([verb, rest], index) => (
          <li
            key={verb}
            className={`tour-step${done[index] ? " done" : ""}${progress.step === index + 1 ? " current" : ""}`}
          >
            <b>{index + 1}</b>
            <span><strong>{verb}</strong>{rest}</span>
          </li>
        ))}
      </ol>
      <button className="button primary" id="tourAction" type="button" disabled={busy} onClick={onAction}>
        {ACTIONS[progress.step]}
      </button>
    </section>
  );
}
