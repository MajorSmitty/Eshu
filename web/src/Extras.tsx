import CalendarView from "./Calendar";
import Notes from "./Notes";
import { FormEvent, useEffect, useState } from "react";
import Convert from "./Convert";
import SkillsManager from "./SkillsManager";
import ImportManager from "./ImportManager";

export type Project = { archived?: number; knowledge_enabled?: number; id: number; name: string; system_prompt?: string; default_model?: string };
type Note = { id?: number; title: string; body: string };
type Item = { id: number; name: string };

async function req(path: string, body?: object) {
  const form = body instanceof FormData;
  const res = await fetch("/api" + path, body && {
    method: "POST", body: form ? body : JSON.stringify(body),
    headers: form ? undefined : { "Content-Type": "application/json" },
  });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `Request failed (${res.status})`);
  return res;
}

export const EXTRAS = ["Projects", "Memory", "Notes", "Calendar", "Import", "Skills", "Convert"];

export function Account() {
  const [status, setStatus] = useState("");
  return (
    <>
      <form className="list" onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const { confirm: again, ...values } = Object.fromEntries(new FormData(form));
        if (values.new !== again) { setStatus("The new passwords don't match."); return; }
        try { await req("/password", values); form.reset(); setStatus("Password changed"); }
        catch (x) { setStatus((x as Error).message); }
      }}>
        <input type="password" name="current" placeholder="Current password" autoComplete="current-password" required />
        <input type="password" name="new" placeholder="New password (8+ characters)" autoComplete="new-password" minLength={8} required />
        <input type="password" name="confirm" placeholder="Confirm new password" autoComplete="new-password" minLength={8} required />
        <button>Change my password</button>
      </form>
      <p role="status">{status}</p>
    </>
  );
}

export default function Extras({ view, projects, models, reload }: { view: string; projects: Project[]; models: string[]; reload: () => void }) {
  const [items, setItems] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const list = view === "Notes" ? "/notes" : "";
  const refresh = async () => setItems(list ? await (await req(list)).json() : []);
  useEffect(() => { setItems([]); setStatus(""); refresh().catch((e) => setStatus(e.message)); }, [list, view]);

  const run = (work: (f: FormData) => Promise<string>) => async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget, data = new FormData(form);
    setStatus("Working…");
    try { setStatus(await work(data)); form.reset(); await refresh(); reload(); }
    catch (x) { setStatus((x as Error).message); }
  };
  const remove = (table: string, id: number) => async () => {
    if (!confirm("Delete this?")) return;
    try { await req(`/${table}/${id}/delete`, {}); await refresh(); }
    catch (x) { setStatus((x as Error).message); }
  };
  const rows = (table: string) => items.map((i: Item) =>
    <div className={`row ${table === "memory" ? "memory-row" : ""}`} key={i.id}>
      <span className={table === "memory" ? "memory-text" : undefined}>{i.name}</span>
      <button className={table === "memory" ? "memory-delete" : undefined} onClick={remove(table, i.id)}>Delete</button>
    </div>);

  if (view === "Notes") return <Notes />;
  if (view === "Calendar") return <CalendarView />;
  if (view === "Convert") return <Convert />;

  return (
    <div className={view === "Skills" ? "skills-extras-shell" : view === "Import" ? "import-extras-shell" : "list"}>
      {view !== "Skills" && view !== "Import" && <h2>{view}</h2>}
      {view === "Import" && <ImportManager projects={projects} />}
      {view === "Skills" && <SkillsManager />}
      <p role="status">{status}</p>
    </div>
  );
}
