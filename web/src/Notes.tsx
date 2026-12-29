import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown";
import { request } from "./knowledgeApi";

type Note = { id?: number; title: string; body: string; pinned: number; knowledge_enabled: number; updated_at?: string };
const blank = (): Note => ({ title: "", body: "", pinned: 0, knowledge_enabled: 1 });

const edited = (at?: string) => {
  if (!at) return "";
  const date = new Date(at.replace(" ", "T") + "Z");
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
};

export default function Notes() {
  const [notes, setNotes] = useState<Note[]>([]);
  const [note, setNote] = useState<Note | null>(null);
  const [query, setQuery] = useState("");
  const [preview, setPreview] = useState(false);
  const [state, setState] = useState("");
  // What still has to be saved. Saves run one at a time, so a new note is only created once.
  const pending = useRef<Note | null>(null);
  const openId = useRef<number | undefined>(undefined);
  const draft = useRef(0);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const timer = useRef<number>();

  const load = () => request("/notes").then(setNotes, (e) => setState(e.message));
  useEffect(() => { void load(); return () => { void flush(); }; }, []);

  function flush() {
    window.clearTimeout(timer.current);
    const next = pending.current;
    pending.current = null;
    if (!next || (!next.id && !next.title.trim() && !next.body.trim())) return queue.current;
    const which = draft.current;
    queue.current = queue.current.then(async () => {
      try {
        const id = next.id ?? (which === draft.current ? openId.current : undefined);
        const saved = await request("/notes", { id, title: next.title, body: next.body });
        if (which === draft.current) {
          openId.current = saved.id;
          setNote((now) => now && { ...now, id: saved.id });
          setState("Saved");
        }
        await load();
      } catch (e) { setState(`Not saved: ${(e as Error).message}`); pending.current ??= next; }
    });
    return queue.current;
  }

  function change(part: Partial<Note>) {
    if (!note) return;
    const next = { ...note, ...part };
    setNote(next);
    pending.current = next;
    setState("Saving…");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), 800);
  }

  async function open(next: Note | null) {
    await flush();
    draft.current += 1;
    openId.current = next?.id;
    setNote(next ? { ...next, title: next.title === "Untitled" ? "" : next.title } : null);
    setPreview(!!next?.id && /(^|\n)(#{1,6} |[-*] |\d+\. |```)/.test(next.body));
    setState("");
  }

  async function act(path: string, body: unknown, part: Partial<Note>) {
    try { await request(path, body); setNote((now) => now && { ...now, ...part }); await load(); }
    catch (e) { setState((e as Error).message); }
  }

  async function remove() {
    if (!note?.id || !confirm("Delete this note?")) return;
    window.clearTimeout(timer.current);
    pending.current = null;
    await queue.current;
    try { await request(`/notes/${note.id}/delete`, {}); draft.current += 1; openId.current = undefined; setNote(null); await load(); }
    catch (e) { setState((e as Error).message); }
  }

  const needle = query.trim().toLowerCase();
  const shown = notes.filter((n) => !needle || `${n.title}\n${n.body}`.toLowerCase().includes(needle));

  return <div className={"notes-page" + (note ? " note-open" : "")}>
    <aside className="notes-list">
      <div className="notes-head"><h2>Notes</h2><button className="primary" onClick={() => void open(blank())}>+ New note</button></div>
      <input type="search" placeholder="Search notes" aria-label="Search notes" value={query} onChange={(e) => setQuery(e.target.value)} />
      <div className="notes-scroll">
        {shown.map((n) => <button key={n.id} className={"note-item" + (note?.id === n.id ? " on" : "")} onClick={() => void open(n)}>
          <strong>{n.pinned ? "📌 " : ""}{n.title}</strong>
          <span>{n.body.replace(/[#*`>_\n]+/g, " ").trim().slice(0, 90) || "Empty note"}</span>
          <small>{edited(n.updated_at)}</small>
        </button>)}
        {!shown.length && <p className="notes-empty">{notes.length ? "No notes match." : "No notes yet."}</p>}
      </div>
    </aside>
    {note ? <section className="note-editor">
      <div className="note-bar">
        <button className="note-back" onClick={() => void open(null)}>‹ Notes</button>
        <div className="segmented" role="group" aria-label="View">
          <button aria-pressed={!preview} onClick={() => setPreview(false)}>Write</button>
          <button aria-pressed={preview} onClick={() => setPreview(true)}>Preview</button>
        </div>
        <span className="note-state" role="status">{state}</span>
        {note.id && <>
          <button aria-pressed={!!note.pinned} onClick={() => void act(`/notes/${note.id}/pin`, { pinned: !note.pinned }, { pinned: note.pinned ? 0 : 1 })}>{note.pinned ? "Unpin" : "Pin"}</button>
          <a href={`/api/notes/${note.id}/export`} download onClick={() => void flush()}>Export</a>
          <button className="danger-outline" onClick={() => void remove()}>Delete</button>
        </>}
      </div>
      <input className="note-title" placeholder="Title" aria-label="Title" value={note.title} onChange={(e) => change({ title: e.target.value })} />
      {preview
        ? <div className="note-preview">{note.body.trim() ? <Markdown text={note.body} /> : <p className="notes-empty">Nothing to preview.</p>}</div>
        : <textarea placeholder="Write… Markdown works for headings, lists and code." aria-label="Note" value={note.body} onChange={(e) => change({ body: e.target.value })} />}
      {note.id && <label className="note-include"><input type="checkbox" checked={!!note.knowledge_enabled}
        onChange={(e) => void act(`/knowledge/notes/${note.id}`, { enabled: e.target.checked }, { knowledge_enabled: e.target.checked ? 1 : 0 })} />
        Include in Eshu's knowledge</label>}
    </section> : <section className="note-editor note-none"><p>Pick a note, or start a new one.</p></section>}
  </div>;
}
