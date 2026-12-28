import { useState } from "react";

import { api } from "../api.ts";

export function McpInspector({ onNotice }: { onNotice: (text: string, isError: boolean) => void }) {
  const [output, setOutput] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function inspect() {
    setBusy(true);
    setOutput("Connecting to Managed MCP...");
    try {
      const result = await api.inspectMcp();
      setOutput(JSON.stringify(result, null, 2));
      const verified = result.configured && result.errors.length === 0;
      onNotice(verified ? "Managed MCP verified." : "Managed MCP did not pass every check.", !verified);
    } catch (error) {
      setOutput((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mcp-card">
      <h4>Managed MCP inspector</h4>
      <p className="subtle">Runs fixed, read-only calls that list databases, tables and the memory schema.</p>
      <button className="button ghost" type="button" disabled={busy} onClick={inspect}>Verify Managed MCP</button>
      {output !== null && <pre>{output}</pre>}
    </div>
  );
}
