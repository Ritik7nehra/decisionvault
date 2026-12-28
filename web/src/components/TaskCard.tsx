// One task of an orchestration run, with the buttons its state allows.

import type { RunTask } from "../types.ts";

export const TASK_LABELS: Record<string, string> = {
  pending: "Not started",
  awaiting_approval: "Needs approval",
  approved: "Approved",
  running: "Running",
  handed_off: "With an agent",
  succeeded: "Done",
  failed: "Failed",
  rejected: "Rejected",
  blocked: "Blocked",
  skipped: "Skipped",
  cancelled: "Cancelled",
};

export function tone(status: string): string {
  if (["awaiting_approval", "waiting", "handed_off", "paused"].includes(status)) return "proposed";
  if (["failed", "rejected", "blocked"].includes(status)) return "danger";
  if (["succeeded", "completed", "approved", "running"].includes(status)) return "active";
  return "superseded";
}

const show = (value: unknown) => (Array.isArray(value) ? value.join(", ") : String(value));

/** A sentence about what a tool returned. */
export function outcome(result: Record<string, unknown>): string {
  if (Array.isArray(result.decisions)) {
    const subjects = (result.decisions as { subject: string }[]).map((item) => item.subject);
    return subjects.length ? `Approved decisions found: ${subjects.join(", ")}` : "No approved decision found.";
  }
  if (Array.isArray(result.cases)) return result.cases.join("; ");
  if (Array.isArray(result.issues) && !result.note) {
    const issues = result.issues as { key: string; summary: string }[];
    const found = issues.map((issue) => `${issue.key} ${issue.summary}`).join("; ");
    return found ? `Issues found: ${found}` : "No issue found.";
  }
  if (typeof result.summary === "string") return `${show(result.reported_by)} reported: ${result.summary}`;
  return Object.entries(result)
    .filter(([key]) => key !== "simulated")
    .map(([key, value]) => `${key.replaceAll("_", " ")}: ${show(value)}`)
    .join(" · ");
}

interface Props {
  task: RunTask;
  canApprove: boolean;
  busy: boolean;
  onDecide: (task: RunTask, approve: boolean) => void;
  onRetry: (task: RunTask) => void;
  onReport: (task: RunTask) => void;
}

export function TaskCard({ task, canApprove, busy, onDecide, onRetry, onReport }: Props) {
  const waiting = task.status === "awaiting_approval";
  return (
    <article className={`memory task ${tone(task.status)}`}>
      <div className="memory-head">
        <span className="type">
          {task.step} · {task.role}
        </span>
        <span className={`status ${tone(task.status)}`}>{TASK_LABELS[task.status] ?? task.status}</span>
      </div>
      <h3>{task.title}</h3>
      <p className="subtle">
        {task.tool}
        {task.simulated && " · simulated"}
        {task.tool.startsWith("jira.") && !task.simulated && " · real Jira"}
        {task.needs_approval && " · needs an approver"}
      </p>
      {waiting && (
        // The person approves these exact values, so all of them are shown.
        <dl className="arguments">
          {Object.entries(task.arguments).map(([name, value]) => (
            <div key={name}>
              <dt>{name.replaceAll("_", " ")}</dt>
              <dd>{show(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {task.result && <p className="outcome-text">{outcome(task.result)}</p>}
      {task.error && (
        <p className="task-error">
          {task.error === "outcome_unknown"
            ? "The call may have happened. Check the target system before retrying."
            : task.error}
        </p>
      )}
      {waiting && (
        <div className="resolve">
          <button type="button" className="button primary" disabled={!canApprove || busy} onClick={() => onDecide(task, true)}>
            Approve
          </button>
          <button type="button" className="button ghost" disabled={!canApprove || busy} onClick={() => onDecide(task, false)}>
            Reject
          </button>
        </div>
      )}
      {task.status === "failed" && (
        <div className="resolve">
          <button type="button" className="button ghost" disabled={busy} onClick={() => onRetry(task)}>
            Retry
          </button>
        </div>
      )}
      {task.status === "handed_off" && (
        <div className="resolve">
          <span className="subtle">A person’s agent reports this over MCP.</span>
          <button type="button" className="link" disabled={busy} onClick={() => onReport(task)}>
            Mark done by hand
          </button>
        </div>
      )}
    </article>
  );
}
