import { dollars, duration, stageBreakdown } from "../format.ts";
import type { Usage } from "../types.ts";

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="tile">
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{detail}</small>
    </div>
  );
}

export function Insights({ usage, error }: { usage: Usage | null; error?: string }) {
  if (error || !usage) {
    return <p className="placeholder">{error ?? "Create a workspace to see speed and cost."}</p>;
  }
  if (!usage.turns) {
    return <p className="placeholder">No measured chat turns in the last 24 hours. Send a message and check back.</p>;
  }
  const stages = stageBreakdown(usage);
  const tokens = `${usage.input_tokens.toLocaleString()} in · ${usage.output_tokens.toLocaleString()} out`;
  return (
    <>
      <div className="tiles">
        <Tile
          label="Chat turns"
          value={String(usage.turns)}
          detail={usage.failed_turns ? `${usage.failed_turns} failed` : "none failed"}
        />
        <Tile
          label="Typical reply"
          value={duration(usage.median_latency_ms)}
          detail={`95th percentile ${duration(usage.p95_latency_ms)}`}
        />
        <Tile label="Model cost" value={dollars(usage.estimated_model_cost_usd)} detail="estimate" />
        <Tile label="Tokens" value={(usage.input_tokens + usage.output_tokens).toLocaleString()} detail={tokens} />
      </div>
      <h4>Average time in each step</h4>
      <div
        className="stack"
        role="img"
        aria-label={stages.map((stage) => `${stage.label} ${duration(stage.ms)}`).join(", ")}
      >
        {stages
          .filter((stage) => stage.ms > 0)
          .map((stage) => (
            <i
              key={stage.key}
              className={stage.key}
              title={`${stage.label}: ${duration(stage.ms)}`}
              style={{ flexGrow: stage.share }}
            />
          ))}
      </div>
      <ul className="legend">
        {stages.map((stage) => (
          <li key={stage.key}>
            <i className={stage.key} />
            <span>{stage.label}</span>
            <b>{duration(stage.ms)}</b>
          </li>
        ))}
      </ul>
      <p className="placeholder">
        Last 24 hours, this workspace only. Cost covers model tokens, not hosting or the database.
      </p>
    </>
  );
}
