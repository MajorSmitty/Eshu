import { FormEvent, useEffect, useState } from "react";
import { request } from "./knowledgeApi";

type Prefs = { enabled: boolean; use_memories: boolean; use_notes: boolean; use_project_docs: boolean;
  use_library_files: boolean; use_chat_history: boolean; max_results: number; min_score: number };
type Memory = { id: number; text: string; category: string; importance: number; excluded: boolean };
type Note = { id: number; title: string; knowledge_enabled: number; snippet: string };
type Chat = { id: number; title: string; project_name?: string | null; knowledge_enabled: number };
type Result = { type: string; id: number; title: string; score: number; snippet: string };

const MATCHER = "nomic-embed-text";
const always = (m: Memory) => m.importance >= 5 || m.category === "preference";

export default function MemorySettings({ isAdmin }: { isAdmin: boolean }) {
  const [prefs, setPrefs] = useState<Prefs>();
  const [memories, setMemories] = useState<Memory[]>([]);
  const [notes, setNotes] = useState<Note[]>([]);
  const [chats, setChats] = useState<Chat[]>([]);
  const [suggest, setSuggest] = useState(false);
  const [text, setText] = useState("");
  const [every, setEvery] = useState(true);
  const [editing, setEditing] = useState<{ id: number; text: string }>();
  const [filter, setFilter] = useState({ memory: "", note: "", chat: "" });
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Result[]>();
  const [matcherMissing, setMatcherMissing] = useState(false);
  const [downloading, setDownloading] = useState("");
  const [status, setStatus] = useState("");

  const load = async () => {
    const [knowledge, facts, noteRows, chatRows, suggesting] = await Promise.all(
      ["/knowledge/settings", "/memory", "/knowledge/notes", "/knowledge/chats", "/knowledge/suggest"].map((p) => request(p)));
    setPrefs(knowledge.settings); setMemories(facts); setNotes(noteRows); setChats(chatRows); setSuggest(suggesting.enabled);
  };
  const checkMatcher = () => request("/manage/models").then(
    (models: { name: string }[]) => setMatcherMissing(!models.some((m) => m.name.startsWith(MATCHER))), () => setMatcherMissing(false));

  useEffect(() => { load().catch((e) => setStatus(e.message)); if (isAdmin) checkMatcher(); }, []);

  const attempt = async (work: () => Promise<unknown>, done = "") => {
    setStatus("");
    try { await work(); await load(); setStatus(done); }
    catch (e) { setStatus((e as Error).message); }
  };

  const add = (event: FormEvent) => {
    event.preventDefault();
    attempt(async () => {
      await request("/memory", { text, category: "general", importance: every ? 5 : 3 });
      setText("");
    }, "Saved.");
  };
  const update = (m: Memory, changes: Partial<Memory>) =>
    attempt(() => request(`/memory/${m.id}/update`, { text: m.text, category: m.category, importance: m.importance, ...changes }));
  const setSources = (changes: Partial<Prefs>) => attempt(() => request("/knowledge/settings", { ...prefs, ...changes }), "Saved.");

  async function downloadMatcher() {
    setDownloading("Starting download…"); setStatus("");
    try {
      const res = await fetch("/api/manage/models/pull", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: MATCHER }) });
      if (!res.ok || !res.body) throw new Error("The download could not start.");
      const reader = res.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines.filter(Boolean)) {
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          setDownloading(event.total ? `Downloading… ${Math.round(100 * (event.completed ?? 0) / event.total)}%` : "Downloading…");
        }
      }
      await checkMatcher();
      setStatus("Installed. Matching now works by meaning.");
    } catch (e) { setStatus((e as Error).message); }
    finally { setDownloading(""); }
  }

  async function test(event: FormEvent) {
    event.preventDefault();
    try { setResults(await request(`/knowledge/search?q=${encodeURIComponent(query.trim())}`)); }
    catch (e) { setStatus((e as Error).message); }
  }

  const matching = (value: string, find: string) => value.toLowerCase().includes(find.trim().toLowerCase());
  const shown = memories.filter((m) => matching(m.text, filter.memory));
  const source = (key: keyof Prefs, title: string, detail: string) => prefs && (
    <label className="knowledge-source">
      <input type="checkbox" checked={!!prefs[key]} disabled={key !== "enabled" && !prefs.enabled} onChange={(e) => setSources({ [key]: e.target.checked })} />
      <span><strong>{title}</strong><small>{detail}</small></span>
    </label>);

  return (
    <section className="knowledge-page">
      <div className="knowledge-heading"><div><h2>Memory</h2><p>What Eshu knows about you, and what it may draw on when it answers. Journal entries are never used.</p></div></div>
      <p className="knowledge-status" role="status">{status}</p>

      {matcherMissing && <div className="knowledge-panel">
        <h3>Better matching</h3>
        <p>Eshu currently finds memories, notes and documents by shared words. Installing {MATCHER} (about 275 MB, through Ollama) lets it match by meaning.</p>
        <div><button disabled={!!downloading} onClick={downloadMatcher}>{downloading || `Install ${MATCHER}`}</button></div>
      </div>}

      <div className="knowledge-panel">
        <h3>About you</h3>
        <form className="knowledge-memory-create" onSubmit={add}>
          <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} maxLength={600} placeholder="For example: I prefer TypeScript" aria-label="New memory" required />
          <div className="knowledge-memory-fields">
            <label><input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} /> Use in every answer</label>
            <button>Remember</button>
          </div>
        </form>
        {memories.filter(always).length > 20 && <small>Only 20 memories can be used in every answer. The rest are used when they match the question.</small>}
        {memories.length > 8 && <input value={filter.memory} onChange={(e) => setFilter({ ...filter, memory: e.target.value })} placeholder="Search memories" aria-label="Search memories" />}
        <div className="knowledge-memory-list">
          {memories.length === 0 && <p className="knowledge-empty">Nothing saved yet.</p>}
          {shown.map((m) => <article key={m.id} className={m.excluded ? "excluded" : ""}>
            {editing?.id === m.id ? <div className="knowledge-memory-edit">
              <textarea rows={3} value={editing.text} maxLength={600} onChange={(e) => setEditing({ id: m.id, text: e.target.value })} aria-label="Edit memory" />
              <div className="knowledge-memory-fields">
                <button type="button" onClick={() => { update(m, { text: editing.text }); setEditing(undefined); }}>Save</button>
                <button type="button" onClick={() => setEditing(undefined)}>Cancel</button>
              </div>
            </div> : <>
              <div className="knowledge-memory-content"><p>{m.text}</p>{m.excluded && <small>Turned off</small>}</div>
              <label className="knowledge-inline-toggle"><input type="checkbox" checked={always(m)} onChange={(e) => update(m, e.target.checked
                ? { importance: 5 } : { importance: 3, category: m.category === "preference" ? "general" : m.category })} /> Every answer</label>
              <div className="knowledge-memory-actions">
                <button type="button" onClick={() => setEditing({ id: m.id, text: m.text })}>Edit</button>
                <button type="button" onClick={() => attempt(() => request(`/memory/${m.id}/exclude`, { excluded: !m.excluded }))}>{m.excluded ? "Turn on" : "Turn off"}</button>
                <button type="button" className="danger-outline" onClick={() => confirm("Delete this memory?") && attempt(() => request(`/memory/${m.id}/delete`, {}), "Deleted.")}>Delete</button>
              </div>
            </>}
          </article>)}
        </div>
        <label className="knowledge-source">
          <input type="checkbox" checked={suggest} onChange={(e) => attempt(() => request("/knowledge/suggest", { enabled: e.target.checked }), "Saved.")} />
          <span><strong>Suggest memories from chats</strong><small>After a reply, Eshu may ask to remember something you said. Nothing is saved until you approve it. This runs your model a second time.</small></span>
        </label>
      </div>

      {prefs && <div className="knowledge-panel">
        <h3>What Eshu can use</h3>
        {source("enabled", "Use saved knowledge", "Turn everything below off at once.")}
        <div className="knowledge-sources">
          {source("use_memories", "Memories", "The list above.")}
          {source("use_notes", "Notes", "Your notes, when they match the question.")}
          {source("use_project_docs", "Project files", "Files and folders of the chat's project.")}
          {source("use_library_files", "Brain", "Books and documents you add in Settings → Brain.")}
          {source("use_chat_history", "Past chats", "Other chats in the same project.")}
        </div>
      </div>}

      <details className="knowledge-panel">
        <summary>Notes ({notes.filter((n) => n.knowledge_enabled).length} of {notes.length} included)</summary>
        {notes.length > 0 && <input value={filter.note} onChange={(e) => setFilter({ ...filter, note: e.target.value })} placeholder="Search notes" aria-label="Search notes" />}
        <div className="knowledge-source-list scroll">
          {notes.length === 0 && <p className="knowledge-empty">No notes yet.</p>}
          {notes.filter((n) => matching(`${n.title} ${n.snippet}`, filter.note)).map((n) => <article key={n.id} className={n.knowledge_enabled ? "" : "excluded"}>
            <div className="knowledge-source-description"><strong>{n.title || "Untitled"}</strong><small>{n.snippet}</small></div>
            <label className="knowledge-inline-toggle"><input type="checkbox" checked={!!n.knowledge_enabled} onChange={() => attempt(() => request(`/knowledge/notes/${n.id}`, { enabled: !n.knowledge_enabled }))} /> Include</label>
          </article>)}
        </div>
      </details>

      <details className="knowledge-panel">
        <summary>Past chats ({chats.filter((c) => c.knowledge_enabled).length} of {chats.length} included)</summary>
        {chats.length > 0 && <>
          <div className="knowledge-bulk-actions">
            <button type="button" onClick={() => attempt(() => request("/knowledge/chats/bulk", { enabled: true }), "All past chats included.")}>Include all</button>
            <button type="button" onClick={() => attempt(() => request("/knowledge/chats/bulk", { enabled: false }), "All past chats left out.")}>Include none</button>
          </div>
          <input value={filter.chat} onChange={(e) => setFilter({ ...filter, chat: e.target.value })} placeholder="Search chats" aria-label="Search chats" />
        </>}
        <div className="knowledge-source-list scroll">
          {chats.length === 0 && <p className="knowledge-empty">No past chats yet.</p>}
          {chats.filter((c) => matching(`${c.title} ${c.project_name ?? ""}`, filter.chat)).map((c) => <article key={c.id} className={c.knowledge_enabled ? "" : "excluded"}>
            <div className="knowledge-source-description"><strong>{c.title || `Chat #${c.id}`}</strong>{c.project_name && <small>{c.project_name}</small>}</div>
            <label className="knowledge-inline-toggle"><input type="checkbox" checked={!!c.knowledge_enabled} onChange={() => attempt(() => request(`/knowledge/chats/${c.id}`, { enabled: !c.knowledge_enabled }))} /> Include</label>
          </article>)}
        </div>
      </details>

      <details className="knowledge-panel">
        <summary>Check what Eshu would find</summary>
        <form className="knowledge-search" onSubmit={test}>
          <input value={query} onChange={(e) => setQuery(e.target.value)} minLength={2} required placeholder="Type a question" aria-label="Test question" />
          <button>Search</button>
        </form>
        {results && <div className="knowledge-results">
          {results.length === 0 && <p className="knowledge-empty">Nothing matched. Memories marked “every answer” are sent anyway.</p>}
          {results.map((r, i) => <article key={i}><div><span className="knowledge-type">{r.type.replace(/_/g, " ")}</span><strong>{r.title}</strong></div><p>{r.snippet}</p></article>)}
        </div>}
      </details>

      <p className="knowledge-privacy">Everything here is private to your account. Discord has its own sharing switches.</p>
    </section>
  );
}
