import { FormEvent, useEffect, useState } from "react";

async function req(path: string, body?: object) {
  const form = body instanceof FormData;
  const res = await fetch("/api" + path, body && {
    method: "POST", body: form ? body : JSON.stringify(body),
    headers: form ? undefined : { "Content-Type": "application/json" },
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
  return data;
}

export function RestoreMine() {
  const [status, setStatus] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setStatus("Restoring…");
    try {
      const { added } = await req("/restore", new FormData(e.currentTarget));
      alert(`Restored ${added} items.`);
      window.location.reload();
    } catch (x) { setStatus((x as Error).message); }
  }
  return (
    <form className="list" onSubmit={submit}>
      <h2>Backup and restore</h2>
      <a href="/api/export" download>Download a backup of my data</a>
      <p className="system-muted">Restoring adds whatever is in the backup and isn't here already. It doesn't delete anything, though some settings go back to how they were in the backup.</p>
      <input type="file" name="file" accept=".zip" required />
      <button>Restore from backup</button>
      <p role="status">{status}</p>
    </form>
  );
}

type Backup = { name: string; size: number; made: string; in_default: boolean };
type State = { path: string; default_path: string; is_default: boolean; available: boolean; hours: number; keep: number; items: Backup[] };
const when = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

export function Snapshots() {
  const [state, setState] = useState<State | null>(null);
  const [password, setPassword] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [desktop, setDesktop] = useState<any>((window as any).pywebview?.api);
  const fail = (e: Error) => setStatus(e.message);
  const load = () => req("/backups").then(setState, fail);
  useEffect(() => {
    load();
    const ready = () => setDesktop((window as any).pywebview?.api);
    window.addEventListener("pywebviewready", ready);
    return () => window.removeEventListener("pywebviewready", ready);
  }, []);

  if (!state) return <><h2>Backups</h2><p role="status">{status || "Loading…"}</p></>;

  async function backUp() {
    setBusy(true); setStatus("Backing up…");
    try {
      const done = await req("/backups", {});
      setStatus(done.fell_back ? "Your folder couldn't be reached, so the backup was saved to the default folder." : "Backup created");
      await load();
    } catch (e) { fail(e as Error); }
    finally { setBusy(false); }
  }
  async function useFolder(path: string) {
    const move = state!.items.length > 0 && confirm("Move your existing backups to the new folder too?\n\nOK moves them. Cancel leaves them where they are, and they will no longer be listed unless they are in the default folder.");
    setStatus("Saving…");
    try {
      const next = await req("/backups/folder", { path, move });
      setState(next);
      setStatus("Backup folder saved" + (next.moved ? `, ${next.moved} backup(s) moved` : "") + (next.stuck ? `, ${next.stuck} couldn't be moved` : ""));
    } catch (e) { fail(e as Error); }
  }
  async function pick() {
    const path = await desktop.pick_folder();
    if (path) await useFolder(path);
  }
  const schedule = (change: Partial<State>) => req("/backups/schedule", { hours: state.hours, keep: state.keep, ...change })
    .then((next) => { setState(next); setStatus("Schedule saved"); }, fail);
  function withPassword(path: string, name: string, question: string, after: (next: any) => void) {
    if (!password) return setStatus("Enter your admin password first.");
    if (!confirm(question)) return;
    req(path, { name, password }).then(after, fail);
  }

  return (
    <>
      <h2>Backups</h2>
      <p role="status" className="backup-status">{status}</p>
      <div className="card backup-card">
        <h3>Save location</h3>
        <code className="backup-path">{state.path}</code>
        <p className="system-muted">{state.is_default ? "This is the default folder." : `If this folder can't be reached, Eshu saves to ${state.default_path} instead.`}</p>
        {!state.available && <p className="backup-warning" role="alert">This folder can't be reached right now. Check that the drive is plugged in.</p>}
        <p className="system-muted">A backup holds everyone's chats and data and isn't encrypted. Be careful with shared or cloud-synced folders.</p>
        {desktop?.pick_folder
          ? <div className="backup-actions">
            <button onClick={() => void pick()}>Change folder</button>
            <button onClick={() => req("/backups/open", {}).catch(fail)}>Open folder</button>
            {!state.is_default && <button onClick={() => void useFolder("")}>Use default</button>}
          </div>
          : <p className="system-muted">To change the folder, open Eshu's desktop window on the computer that runs it.</p>}
      </div>
      <div className="card backup-card">
        <h3>Schedule</h3>
        <label>Back up <select value={state.hours} onChange={(e) => schedule({ hours: +e.target.value })}>
          <option value={6}>every 6 hours</option><option value={24}>daily</option><option value={168}>weekly</option>
        </select></label>
        <label>Keep the newest <select value={state.keep} onChange={(e) => schedule({ keep: +e.target.value })}>
          {[7, 14, 30, 60].map((n) => <option key={n} value={n}>{n} backups</option>)}
        </select></label>
        <p className="system-muted">Backups happen while Eshu is running. Older ones are removed automatically.</p>
        <div className="backup-actions"><button disabled={busy} onClick={() => void backUp()}>Back up now</button></div>
      </div>
      <h3>Saved backups ({state.items.length})</h3>
      {state.items.length > 0 && <input type="password" placeholder="Admin password (to restore or delete)" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
      {state.items.map((b) => <div className="card row backup-row" key={b.name}>
        <span><b>{when(b.made)}</b><small>{(b.size / 1048576).toFixed(1)} MB{b.in_default ? " · in the default folder" : ""}</small></span>
        <span className="backup-actions">
          <button onClick={() => withPassword("/backups/restore", b.name, `Restore the backup from ${when(b.made)}? Everyone's data goes back to that moment, and all users are signed out.`, () => window.location.reload())}>Restore</button>
          <button onClick={() => withPassword("/backups/delete", b.name, `Delete the backup from ${when(b.made)}? This cannot be undone.`, (next) => { setState(next); setStatus("Backup deleted"); })}>Delete</button>
        </span>
      </div>)}
      {!state.items.length && <p className="system-muted">No backups yet.</p>}
    </>
  );
}

type Entry = { id: number; at: string; actor: string; action: string; target: string; kind: string };

export function ActivityLog() {
  const [rows, setRows] = useState<Entry[]>([]);
  const [status, setStatus] = useState("Loading…");
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [shown, setShown] = useState(100);
  const load = () => req("/audit").then((d) => { setRows(d); setStatus(""); }, (e) => setStatus(e.message));
  useEffect(() => { load(); }, []);

  const needle = query.trim().toLowerCase();
  const matches = rows.filter((r) => (!kind || r.kind === kind) && (!needle || `${r.actor} ${r.action} ${r.target}`.toLowerCase().includes(needle)));
  const time = (r: Entry) => new Date(r.at.replace(" ", "T") + "Z");
  const days: [string, Entry[]][] = [];
  for (const r of matches.slice(0, shown)) {
    const day = time(r).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" });
    if (days[days.length - 1]?.[0] !== day) days.push([day, []]);
    days[days.length - 1][1].push(r);
  }
  return (
    <>
      <h2>Activity log</h2>
      <p className="system-muted">Sign-ins and changes to accounts, backups and settings.</p>
      <div className="log-tools">
        <input type="search" placeholder="Search by name or action" aria-label="Search the log" value={query} onChange={(e) => setQuery(e.target.value)} />
        <select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All types</option>
          {["Sign-ins", "Accounts", "Backups", "Settings"].map((k) => <option key={k}>{k}</option>)}
        </select>
        <button onClick={load}>Refresh</button>
        <a href="/api/audit.csv" download>Export to file</a>
      </div>
      {days.map(([day, entries]) => <div className="card log-day" key={day}>
        <h3>{day}</h3>
        {entries.map((r) => <div className={"log-entry" + (r.action === "failed to sign in" ? " failed" : "")} key={r.id}>
          <time>{time(r).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</time>
          <span><b>{r.actor}</b> {r.action} {r.target}</span>
        </div>)}
      </div>)}
      {matches.length > shown && <button onClick={() => setShown(shown + 100)}>Show more ({matches.length - shown})</button>}
      <p role="status">{status || (!matches.length ? (rows.length ? "Nothing matches." : "No activity yet.") : "")}</p>
    </>
  );
}
