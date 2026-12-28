import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

interface Props {
  note: string;
  onCreate: (name: string) => Promise<void>;
}

export function WorkspaceModal({ note, onCreate }: Props) {
  const [name, setName] = useState("Demo Workspace");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => input.current?.select(), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    await onCreate(name.trim() || "Demo Workspace");
    setBusy(false);
  }

  return (
    <div className="modal-backdrop">
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="workspaceTitle">
        <div className="logo large" aria-hidden="true">DV</div>
        <h2 id="workspaceTitle">Give your memory space a name</h2>
        <p>No sign-up. A random key is made for this browser, and only its fingerprint is stored.</p>
        <p className="modal-note" role="alert">{note}</p>
        <form id="workspaceForm" onSubmit={submit}>
          <label htmlFor="workspaceInput">Workspace name</label>
          <input
            id="workspaceInput"
            ref={input}
            maxLength={120}
            required
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <button className="button primary" type="submit" disabled={busy}>Create workspace</button>
        </form>
        <p className="subtle">Clearing this browser's site data forgets the key, not the stored records.</p>
      </section>
    </div>
  );
}
