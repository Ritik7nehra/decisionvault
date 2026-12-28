// The Tasks tab: give a goal, read the plan, start it, and decide what needs a person.

import { useEffect, useState } from "react";

import { ApiError, api } from "../api.ts";
import type { Approver } from "../storage.ts";
import type { Run, RunSummary, RunTask, Workspace } from "../types.ts";
import { TaskCard, tone } from "./TaskCard.tsx";

interface Props {
  workspace: Workspace | null;
  active: boolean;
  approver: Approver | null;
  signIn: boolean;
  onApprover: (approver: Approver | null) => void;
  onNotice: (text: string, isError?: boolean) => void;
}

export function Orchestration({ workspace, active, approver, signIn, onApprover, onNotice }: Props) {
  const [goal, setGoal] = useState("");
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [pasted, setPasted] = useState("");

  useEffect(() => {
    if (!active || !workspace) return;
    api.runs(workspace).then(setRuns).catch((error) => onNotice(String(error.message ?? error), true));
  }, [active, workspace]);

  if (!workspace) return <p className="placeholder">Create a workspace to plan work.</p>;

  // Every action shows the run the server returns, and says why if it refuses.
  async function act(action: () => Promise<Run>) {
    setBusy(true);
    try {
      setRun(await action());
      setRuns(await api.runs(workspace!));
    } catch (error) {
      const lapsed = approver && error instanceof ApiError && error.code === "workspace_auth";
      if (lapsed) onApprover(null);
      onNotice(
        lapsed ? "Your approver key has expired or was revoked." : error instanceof Error ? error.message : String(error),
        true,
      );
      // Someone else may have moved the run on, so read it again.
      if (run && error instanceof ApiError && error.status === 409) {
        setRun(await api.run(workspace!, run.id).catch(() => run));
      }
    } finally {
      setBusy(false);
    }
  }

  function keepApprover(key: string) {
    onApprover({ key, signedIn: false, expiresAt: null });
    setPasted("");
  }

  async function signOut() {
    try {
      await api.signOut(workspace!, approver!.key);
      onApprover(null);
      onNotice("Signed out.");
    } catch (error) {
      onNotice(error instanceof Error ? error.message : String(error), true);
    }
  }

  async function setUpApprover() {
    try {
      keepApprover((await api.addApprover(workspace!)).key);
      onNotice("Approver key saved in this browser. Give the MCP server a different key.");
    } catch (error) {
      onNotice(error instanceof Error ? error.message : String(error), true);
    }
  }

  const current = run?.tasks.filter((task) => task.plan_version === run.plan_version) ?? [];
  const finished = run ? ["completed", "partial", "cancelled"].includes(run.status) : false;
  const needsApprover = current.some((task) => task.status === "awaiting_approval") && !approver;

  return (
    <>
      <form
        className="goal-form"
        onSubmit={(event) => {
          event.preventDefault();
          const text = goal.trim();
          if (!text) return;
          void act(async () => {
            const created = await api.createRun(workspace, text);
            setGoal("");
            return created;
          });
        }}
      >
        <label className="visually-hidden" htmlFor="goal">Goal</label>
        <textarea
          id="goal"
          rows={2}
          maxLength={2000}
          placeholder="A goal, for example: Fix the login bug and tell the team"
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
        />
        <button className="button primary" type="submit" disabled={busy || !goal.trim()}>
          Make plan
        </button>
      </form>
      <p className="subtle">Planning runs nothing. A step marked simulated touches no real system.</p>

      {runs.length > 0 && (
        <select
          className="run-picker"
          aria-label="Earlier runs"
          value={run?.id ?? ""}
          onChange={(event) => {
            if (event.target.value) void act(() => api.run(workspace, event.target.value));
          }}
        >
          <option value="">Choose a run…</option>
          {runs.map((item) => (
            <option key={item.id} value={item.id}>
              {item.status}
              {item.waiting_approvals ? ` (${item.waiting_approvals} to approve)` : ""} · {item.goal.slice(0, 60)}
            </option>
          ))}
        </select>
      )}

      {approver ? (
        approver.signedIn && (
          <p className="subtle">
            Signed in as approver until {new Date(approver.expiresAt!).toLocaleTimeString()}.{" "}
            <button type="button" className="link" onClick={() => void signOut()}>Sign out</button>
          </p>
        )
      ) : (
        <details className="approver-setup" open={needsApprover}>
          <summary>Approver access</summary>
          <p>Approvals need their own key, so a script with the workspace key cannot approve.</p>
          {signIn && (
            <a className="button primary" href={`/api/auth/start?workspace=${workspace.id}`}>Sign in</a>
          )}
          <button type="button" className={signIn ? "button ghost" : "button primary"} onClick={() => void setUpApprover()}>
            Set up approver key
          </button>
          <div className="search-row">
            <input type="password" aria-label="Approver key" placeholder="Or paste an approver key" value={pasted} onChange={(event) => setPasted(event.target.value)} />
            <button type="button" className="button ghost" disabled={pasted.trim().length < 20} onClick={() => keepApprover(pasted.trim())}>
              Use
            </button>
          </div>
        </details>
      )}

      {run && (
        <section className="run" aria-label="Run">
          <div className="memory-head">
            <span className={`status ${tone(run.status)}`}>{run.status}</span>
            <span className="subtle">plan {run.plan_version} · {run.planner}</span>
          </div>
          <p className="run-goal">{run.goal}</p>
          {run.conflicts.map((conflict) => (
            <p className="would-replace" key={conflict.subject + conflict.content}>
              <span>Conflicts with an approved decision</span>
              <br />
              {conflict.content}
            </p>
          ))}
          {run.notes.map((note) => (
            <p className="subtle" key={note}>{note}</p>
          ))}
          <div className="resolve">
            {/* "running" here means a request was cut off; carrying on is how it recovers. */}
            {["planned", "waiting", "failed", "running"].includes(run.status) && (
              <button type="button" className="button primary" disabled={busy} onClick={() => void act(() => api.advance(workspace, run.id))}>
                {run.status === "planned" ? "Start" : "Continue"}
              </button>
            )}
            {run.status === "paused" && (
              <button type="button" className="button primary" disabled={busy} onClick={() => void act(() => api.control(workspace, run.id, "resume"))}>
                Resume
              </button>
            )}
            {!finished && run.status !== "paused" && (
              <button type="button" className="button ghost" disabled={busy} onClick={() => void act(() => api.control(workspace, run.id, "pause"))}>
                Pause
              </button>
            )}
            {!finished && (
              <>
                <button type="button" className="button ghost" disabled={busy || !goal.trim()} title="Type the new goal above first" onClick={() => void act(() => api.revise(workspace, run.id, goal.trim()))}>
                  Revise
                </button>
                <button type="button" className="button ghost" disabled={busy} onClick={() => void act(() => api.control(workspace, run.id, "cancel"))}>
                  Cancel
                </button>
              </>
            )}
          </div>

          <div className="memory-list">
            {current.map((task: RunTask) => (
              <TaskCard
                key={task.id}
                task={task}
                canApprove={Boolean(approver)}
                busy={busy}
                onDecide={(item, approve) => void act(() => api.decide(workspace, approver!.key, run.id, item, approve))}
                onRetry={(item) => void act(() => api.retry(approver ? { ...workspace, token: approver.key } : workspace, run.id, item.id))}
                onReport={(item) => void act(() => api.report(workspace, run.id, item.id, "Marked done in the web page."))}
              />
            ))}
          </div>

          <details className="audit">
            <summary>History ({run.audit.length} events)</summary>
            <ol className="steps">
              {run.audit.map((event, index) => (
                <li key={index} className={/denied|failed|rejected|doubt|interrupted/.test(event.event) ? "alert" : ""}>
                  <b>{event.event.replaceAll("_", " ")}</b>
                  {event.step && ` · ${event.step}`}
                  <br />
                  <span className="subtle">
                    {event.actor} · {new Date(event.created_at).toLocaleTimeString()}
                  </span>
                </li>
              ))}
            </ol>
          </details>
        </section>
      )}
    </>
  );
}
