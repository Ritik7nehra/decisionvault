import type { Config } from "../types.ts";

function statuses(config: Config): [ok: boolean, label: string][] {
  const bedrock = config.ai_mode === "bedrock";
  return [
    [config.database_configured, "CockroachDB"],
    [bedrock, bedrock ? `Bedrock ${config.aws_region}` : "Offline mode"],
    [true, `Vector ${config.embedding_dimension}`],
    ...(config.mcp_inspector_enabled
      ? [[config.mcp_configured, "Managed MCP"] as [boolean, string]]
      : []),
  ];
}

function toggleTheme() {
  const root = document.documentElement;
  const current =
    root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = current === "dark" ? "light" : "dark";
  root.dataset.theme = next;
  try {
    localStorage.setItem("decisionvault.theme", next);
  } catch {
    // The choice then lasts only until the page closes.
  }
}

interface Props {
  config: Config | null;
  workspaceName: string | null;
}

export function Header({ config, workspaceName }: Props) {
  return (
    <header className="topbar">
      <div className="brand">
        <div className="logo" aria-hidden="true">DV</div>
        <div>
          <h1>DecisionVault</h1>
          <p>Remembers <em>why</em> your team decided.</p>
        </div>
      </div>
      <div className="status-row">
        {config ? (
          statuses(config).map(([ok, label]) => (
            <span key={label} className={`pill ${ok ? "ok" : "warn"}`}>{label}</span>
          ))
        ) : (
          <span className="pill">Loading...</span>
        )}
      </div>
      <div className="top-actions">
        <span className="workspace-name">{workspaceName ?? "No workspace"}</span>
        <button
          className="icon-button"
          type="button"
          title="Switch light or dark"
          aria-label="Switch light or dark"
          onClick={toggleTheme}
        >
          ◐
        </button>
      </div>
    </header>
  );
}
