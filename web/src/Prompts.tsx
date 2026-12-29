import { FormEvent, useEffect, useState } from "react";

export type Mode = "general" | "humanize" | "debug";
type Prompt = { id?: number; title: string; body: string; mode: Mode };
const EMPTY: Prompt = { title: "", body: "", mode: "general" };
const SCREENS: Record<Mode, string> = { general: "Chat", humanize: "Humanizer", debug: "Code Copilot" };

async function req(path: string, body?: object) {
  const res = await fetch("/api" + path, body && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
  return data;
}

export default function Prompts({ builtIn, onUse }: { builtIn: [string, Mode, string][]; onUse: (mode: Mode, text: string) => void }) {
  const [mine, setMine] = useState<Prompt[]>([]);
  const [draft, setDraft] = useState<Prompt>(EMPTY);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const fail = (x: unknown) => setStatus((x as Error).message);
  const refresh = () => req("/prompts").then(setMine, fail);
  useEffect(() => { refresh(); }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await req("/prompts", draft);
      setDraft(EMPTY); setStatus("Prompt saved");
      await refresh();
    } catch (x) { fail(x); }
    setBusy(false);
  }

  async function remove(p: Prompt) {
    if (!confirm(`Delete "${p.title}"?`)) return;
    try {
      await req(`/prompts/${p.id}/delete`, {});
      if (draft.id === p.id) setDraft(EMPTY);
      await refresh();
    } catch (x) { fail(x); }
  }

  return (
    <div className="list">
      <h2>Prompts</h2>
      <form className="list prompt-form" onSubmit={save}>
        <input placeholder="Prompt name" aria-label="Prompt name" maxLength={80} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required />
        <textarea rows={4} placeholder="Prompt text" aria-label="Prompt text" maxLength={8000} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} required />
        <div className="row">
          <label>Use in <select value={draft.mode} onChange={(e) => setDraft({ ...draft, mode: e.target.value as Mode })}>
            {Object.entries(SCREENS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select></label>
          {draft.id && <button type="button" onClick={() => setDraft(EMPTY)}>Cancel</button>}
          <button className="send" disabled={busy}>{draft.id ? "Save changes" : "Save prompt"}</button>
        </div>
        <p role="status">{status}</p>
      </form>
      <h3>My prompts</h3>
      {!mine.length && <p>No saved prompts yet.</p>}
      {mine.map((p) => <div className="row" key={p.id}>
        <button className="grow" title={p.body} onClick={() => onUse(p.mode, p.body)}>{p.title} <small>· {SCREENS[p.mode]}</small></button>
        <button aria-label={`Edit ${p.title}`} onClick={() => { setDraft(p); setStatus(""); }}>Edit</button>
        <button aria-label={`Delete ${p.title}`} onClick={() => remove(p)}>Delete</button>
      </div>)}
      <h3>Built in</h3>
      {builtIn.map(([name, mode, text]) => <button key={name} onClick={() => onUse(mode, text)}>{name}</button>)}
    </div>
  );
}
