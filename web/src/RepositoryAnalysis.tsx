import { copyText } from "./clipboard";
import { FormEvent, MouseEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import Markdown from "./Markdown";
import { request } from "./knowledgeApi";

type Project = { id: number; name: string };
type Repository = {
  id: number; name: string; archive_name: string; folder: string; project_id?: number | null;
  indexed_files: number; skipped_count: number; total_chars: number; updated_at: string;
};
type RepoFile = { path: string; language: string; line_count: number };
type Node = { name: string; path: string; file?: RepoFile; children: Node[]; count: number };
type Hit = { path: string; line: number; snippet?: string; name?: string };
type Source = { id: number; title: string; line_start: number; line_end: number; snippet: string };
type Turn = { id?: number; question: string; answer: string; sources: Source[]; warnings?: string[]; model?: string };
type Architecture = {
  file_count: number; key_files: { path: string; category: string; lines: number }[];
  docker_services: { name: string; path: string; line: number }[];
  routes: { method: string; path: string; file: string; line: number }[];
  dependency_edges: { from: string; to: string }[];
};
type Tab = "files" | "search" | "symbols" | "map" | "ask";
const TABS: [Tab, string][] = [["files", "Files"], ["search", "Search"], ["symbols", "Symbols"], ["map", "Map"], ["ask", "Ask"]];
const PAGE = 250;

const size = (chars: number) => chars < 1024 * 1024 ? `${Math.max(1, Math.round(chars / 1024))} KB` : `${(chars / 1024 / 1024).toFixed(1)} MB`;

async function call(path: string, method: string, body?: FormData) {
  const response = await fetch("/api" + path, { method, body });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  return data;
}

function buildTree(files: RepoFile[]): Node[] {
  const root: Node = { name: "", path: "", children: [], count: 0 };
  for (const file of files) {
    const parts = file.path.split("/");
    let parent = root;
    parts.forEach((part, i) => {
      const last = i === parts.length - 1;
      let node = parent.children.find((n) => n.name === part && !n.file === !last);
      if (!node) {
        node = { name: part, path: parts.slice(0, i + 1).join("/"), children: [], count: 0, file: last ? file : undefined };
        parent.children.push(node);
      }
      node.count += 1;
      parent = node;
    });
  }
  const sort = (nodes: Node[]) => {
    nodes.sort((a, b) => (!a.file === !b.file ? a.name.localeCompare(b.name) : a.file ? 1 : -1));
    nodes.forEach((n) => sort(n.children));
  };
  sort(root.children);
  return root.children;
}

// Turns `path/to/file:L3-L9` in an answer into a link, leaving code blocks as they are.
const linkCitations = (text: string) => text.split(/(```[\s\S]*?(?:```|$))/).map((part, i) =>
  i % 2 ? part : part.replace(/`?\b((?:[\w.@+-]+\/)*[\w.@+-]+\.?[\w]*:L\d+(?:-L\d+)?)`?/g, "[`$1`](#cite)")).join("");

function AddRepository({ admin, projects, onClose, onAdded }: { admin: boolean; projects: Project[]; onClose: () => void; onAdded: (id: number) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [kind, setKind] = useState<"folder" | "zip">(admin ? "folder" : "zip");
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const desktop = (window as any).pywebview?.api;
  useEffect(() => { dialog.current?.showModal(); }, []);

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const project = String(data.get("project_id") || "");
    if (!project) data.delete("project_id");
    setBusy(true); setError("");
    try {
      const result = kind === "folder"
        ? await request("/repositories/folder", { path, name: data.get("name"), project_id: project ? +project : null })
        : await call("/repositories", "POST", data);
      onAdded(result.id);
    } catch (x) { setError((x as Error).message); setBusy(false); }
  }

  return <dialog className="event-dialog" ref={dialog} onClose={onClose}>
    <form onSubmit={add}>
      <h3>Add a repository</h3>
      {admin && <div className="segmented" role="group" aria-label="Source">
        <button type="button" aria-pressed={kind === "folder"} onClick={() => setKind("folder")}>Folder on this PC</button>
        <button type="button" aria-pressed={kind === "zip"} onClick={() => setKind("zip")}>ZIP file</button>
      </div>}
      {kind === "folder" ? <>
        <div className="repo-path">
          <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="C:\Users\you\Projects\my-app" aria-label="Folder path" required />
          {desktop?.pick_folder && <button type="button" onClick={async () => { const chosen = await desktop.pick_folder(); if (chosen) setPath(chosen); }}>Browse…</button>}
        </div>
        <p className="system-muted">Eshu reads the files where they are and changes nothing. Use Rescan after you edit them.</p>
      </> : <input type="file" name="file" accept=".zip,application/zip" aria-label="ZIP file" required />}
      <input name="name" placeholder="Name (optional)" aria-label="Name" maxLength={100} />
      {!!projects.length && <select name="project_id" aria-label="Project"><option value="">No project</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}
      <p className="system-muted">Nothing is run. Passwords and keys found in code are blanked out, and dependency folders are left out.</p>
      {error && <p className="event-error" role="alert">{error}</p>}
      <div className="event-actions">
        <button type="button" className="event-cancel" onClick={() => dialog.current?.close()}>Cancel</button>
        <button className="primary" disabled={busy}>{busy ? "Reading files…" : "Add"}</button>
      </div>
    </form>
  </dialog>;
}

export default function RepositoryAnalysis({ projects, admin, onChange, onUseRepository }: {
  projects: Project[]; admin: boolean; onChange: () => void; onUseRepository: (id: number, projectId?: number | null) => void;
}) {
  const [repositories, setRepositories] = useState<Repository[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("files");
  const [tree, setTree] = useState<RepoFile[]>([]);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [file, setFile] = useState<{ path: string; start: number; end: number; total: number; content: string } | null>(null);
  const [mark, setMark] = useState(0);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<{ list: Hit[]; more: boolean } | null>(null);
  const [symbolQuery, setSymbolQuery] = useState("");
  const [symbols, setSymbols] = useState<{ list: Hit[]; title: string; more: boolean } | null>(null);
  const [map, setMap] = useState<Architecture | null>(null);
  const [skipped, setSkipped] = useState<{ path: string; reason: string }[] | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [history, setHistory] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState<{ question: string; answer: string; model: string; status?: string } | null>(null);
  const stop = useRef<AbortController | null>(null);
  const current = useRef<number | null>(null);
  current.current = selectedId;

  const selected = repositories?.find((r) => r.id === selectedId) ?? null;
  const fail = (e: unknown) => setError((e as Error).message);

  async function refresh(preferred?: number) {
    const data: Repository[] = await request("/repositories");
    setRepositories(data);
    const next = preferred ?? current.current;
    setSelectedId(data.some((r) => r.id === next) ? next! : data[0]?.id ?? null);
    onChange();
  }
  useEffect(() => { refresh().catch(fail); return () => stop.current?.abort(); }, []);

  useEffect(() => {
    stop.current?.abort();
    setFile(null); setHits(null); setSymbols(null); setMap(null); setSkipped(null); setTurns([]); setOpen({}); setFilter(""); setTree([]); setHistory([]); setError("");
    if (!selectedId) return;
    let live = true;
    Promise.all([request(`/repositories/${selectedId}/tree`), request(`/repositories/${selectedId}/history`)])
      .then(([t, h]) => { if (live) { setTree(t.files); setHistory(h); } }, (e) => { if (live) fail(e); });
    return () => { live = false; };
  }, [selectedId, version]);

  const needle = filter.trim().toLowerCase();
  const nodes = useMemo(() => buildTree(needle ? tree.filter((f) => f.path.toLowerCase().includes(needle)) : tree), [tree, needle]);

  async function show(path: string, line = 1) {
    if (!selectedId) return;
    const start = Math.max(1, line - 10);
    try {
      const data = await request(`/repositories/${selectedId}/file?path=${encodeURIComponent(path)}&start=${start}&end=${start + PAGE - 1}`);
      setFile({ path, start: data.start, end: data.end, total: data.total_lines, content: data.content });
      setMark(line > 1 ? line : 0); setTab("files"); setError("");
    } catch (e) { fail(e); }
  }
  async function more(before: boolean) {
    if (!file) return;
    const start = before ? Math.max(1, file.start - PAGE) : file.end + 1;
    const end = before ? file.start - 1 : file.end + PAGE;
    try {
      const data = await request(`/repositories/${selectedId}/file?path=${encodeURIComponent(file.path)}&start=${start}&end=${end}`);
      setFile(before ? { ...file, start, content: `${data.content}\n${file.content}` } : { ...file, end: data.end, content: `${file.content}\n${data.content}` });
    } catch (e) { fail(e); }
  }

  async function search(e: FormEvent) {
    e.preventDefault();
    try { const d = await request(`/repositories/${selectedId}/search?q=${encodeURIComponent(query)}&limit=200`); setHits({ list: d.results, more: d.truncated }); setError(""); }
    catch (x) { fail(x); }
  }
  async function findSymbols(e?: FormEvent) {
    e?.preventDefault();
    try {
      const d = await request(`/repositories/${selectedId}/symbols?q=${encodeURIComponent(symbolQuery)}`);
      setSymbols({ list: d.results, title: "", more: d.truncated }); setError("");
    } catch (x) { fail(x); }
  }
  async function whereUsed(name: string) {
    try {
      const d = await request(`/repositories/${selectedId}/references?symbol=${encodeURIComponent(name)}`);
      setSymbols({ list: d.results, title: name, more: d.truncated }); setError("");
    } catch (x) { fail(x); }
  }
  function choose(next: Tab) {
    setTab(next);
    if (next === "map" && !map && selectedId) request(`/repositories/${selectedId}/architecture`).then(setMap, fail);
    if (next === "symbols" && !symbols) void findSymbols();
  }

  async function ask(text: string) {
    const prompt = text.trim();
    if (!selectedId || !prompt || asking) return;
    const id = selectedId, controller = new AbortController();
    stop.current = controller;
    setError(""); setQuestion("");
    let answer = "", model = "", failed = "", status = "";
    setAsking({ question: prompt, answer, model });
    try {
      const response = await fetch(`/api/repositories/${id}/ask`, {
        method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
        body: JSON.stringify({ question: prompt, history: turns.slice(-3).map(({ question, answer }) => ({ question, answer })) }),
      });
      if (!response.ok || !response.body) throw new Error((await response.json().catch(() => null))?.detail || `Request failed (${response.status})`);
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines.filter(Boolean)) {
          const data = JSON.parse(line);
          if (data.error) failed = data.error;
          if (data.model) model = data.model;
          if (data.status) status = data.status;
          if (data.token) answer += data.token;
          if (data.done) {
            const turn = { id: data.id, question: prompt, answer: data.answer, sources: data.sources, warnings: data.citation_warnings, model };
            setTurns((old) => [...old, turn]); setHistory((old) => [turn, ...old]); setAsking(null);
          } else setAsking({ question: prompt, answer, model, status });
        }
        if (done) break;
      }
      if (failed) throw new Error(failed);
    } catch (e) {
      if (current.current !== id) return;
      if (!controller.signal.aborted) { fail(e); setQuestion(prompt); }
      else if (answer) setTurns((old) => [...old, { question: prompt, answer: `${answer}\n\n*Stopped.*`, sources: [], model }]);
    }
    if (current.current === id) setAsking(null);
  }

  function cite(e: MouseEvent) {
    const link = (e.target as HTMLElement).closest('a[href="#cite"]');
    if (!link) return;
    e.preventDefault();
    const found = /^(.+):L(\d+)/.exec(link.textContent ?? "");
    if (!found) return;
    // The model may shorten a path, so match on the end of it too.
    const path = tree.find((f) => f.path === found[1])?.path ?? tree.find((f) => f.path.endsWith("/" + found[1]))?.path;
    if (path) void show(path, +found[2]); else setError(`${found[1]} isn't in this repository.`);
  }

  async function rescan(upload?: File) {
    if (!selected) return;
    setBusy(upload ? "Updating…" : "Rescanning…"); setError(""); setNotice("");
    try {
      let result;
      if (upload) { const data = new FormData(); data.set("file", upload); result = await call(`/repositories/${selected.id}`, "PUT", data); }
      else result = await request(`/repositories/${selected.id}/rescan`, {});
      setNotice(`Up to date: ${result.added} added, ${result.changed} changed, ${result.removed} removed, ${result.unchanged} unchanged.`);
      await refresh(selected.id); setVersion((v) => v + 1);
    } catch (e) { fail(e); }
    setBusy("");
  }
  async function remove() {
    if (!selected || !confirm(`Remove "${selected.name}" and its saved answers from Eshu?${selected.folder ? " Your folder is not touched." : ""}`)) return;
    try { await call(`/repositories/${selected.id}`, "DELETE"); setNotice(""); await refresh(); } catch (e) { fail(e); }
  }
  async function forget(turn: Turn) {
    try { await call(`/repositories/${selectedId}/history/${turn.id}`, "DELETE"); setHistory((old) => old.filter((t) => t.id !== turn.id)); }
    catch (e) { fail(e); }
  }

  function branch(list: Node[], depth: number): ReactNode {
    return list.map((node) => {
      const indent = { paddingLeft: 8 + depth * 14 };
      if (node.file) return <button key={node.path} className={"tree-row" + (file?.path === node.path ? " on" : "")} style={indent} title={`${node.file.line_count} lines`} onClick={() => void show(node.path)}>
        <span>{node.name}</span></button>;
      const expanded = needle ? true : open[node.path] ?? (depth === 0 && list.length < 4);
      return <div key={node.path}>
        <button className="tree-row folder" style={indent} aria-expanded={expanded} onClick={() => setOpen((o) => ({ ...o, [node.path]: !expanded }))}>
          <span>{expanded ? "▾" : "▸"} {node.name}</span><small>{node.count}</small></button>
        {expanded && branch(node.children, depth + 1)}
      </div>;
    });
  }
  const hit = (h: Hit, i: number, extra?: ReactNode) => <div className="repo-hit" key={`${h.path}:${h.line}:${i}`}>
    <button onClick={() => void show(h.path, h.line)}><b>{h.name ?? `${h.path}:${h.line}`}</b><code>{h.name ? `${h.path}:${h.line}` : h.snippet}</code></button>{extra}
  </div>;
  const reply = (t: { question: string; answer: string; model?: string; status?: string }, extra?: ReactNode) => <article className="repo-turn">
    <p className="repo-question">{t.question}</p>
    <div onClick={cite}>{t.answer ? <Markdown text={linkCitations(t.answer)} /> : <p className="system-muted">{t.status || "Reading the code…"}</p>}</div>
    {extra}
  </article>;

  return <div className="repo-page">
    <div className="repo-head">
      <h2>Repository Analysis</h2>
      {!!repositories?.length && <select aria-label="Repository" value={selectedId ?? ""} onChange={(e) => { setSelectedId(+e.target.value); setNotice(""); }}>
        {repositories.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select>}
      <button className={repositories?.length ? "" : "primary"} onClick={() => setAdding(true)}>+ Add repository</button>
    </div>

    {notice && <p className="repo-notice" role="status">{notice}</p>}
    {error && <p className="event-error" role="alert">{error}</p>}

    {repositories && !selected && <div className="repo-blank">
      <h3>Look around a codebase and ask about it</h3>
      <p>Add a {admin ? "project folder or " : ""}ZIP to browse its files, search them and get answers that point to exact lines.</p>
      <button className="primary" onClick={() => setAdding(true)}>+ Add repository</button>
    </div>}

    {selected && <>
      <div className="repo-meta">
        <span title={selected.folder || selected.archive_name}>{selected.folder || selected.archive_name} · {selected.indexed_files} files · {size(selected.total_chars)}
          {selected.skipped_count > 0 && <> · <button className="repo-link" onClick={() => skipped ? setSkipped(null) : request(`/repositories/${selected.id}/skipped`).then((d) => setSkipped(d.files), fail)}>{selected.skipped_count} left out</button></>}</span>
        <div className="repo-actions">
          <button className="primary" onClick={() => onUseRepository(selected.id, selected.project_id)}>Use in Code Copilot</button>
          {selected.folder
            ? admin && <button disabled={!!busy} onClick={() => void rescan()}>{busy || "Rescan"}</button>
            : <label className="repo-update">{busy || "Update from ZIP"}<input type="file" accept=".zip,application/zip" disabled={!!busy} onChange={(e) => { const f = e.target.files?.[0]; if (f) void rescan(f); e.target.value = ""; }} /></label>}
          <button className="danger-outline" onClick={() => void remove()}>Remove</button>
        </div>
      </div>
      {skipped && <div className="repo-skipped">{skipped.map((s, i) => <p key={i}><code>{s.path}</code><span>{s.reason}</span></p>)}
        {!skipped.length && <p>Rescan or update this repository to see which files were left out.</p>}</div>}

      <div className="repo-tabs" role="tablist">{TABS.map(([key, label]) => <button key={key} role="tab" aria-selected={tab === key} onClick={() => choose(key)}>{label}</button>)}</div>

      {tab === "files" && <div className={"repo-files" + (file ? " reading" : "")}>
        <div className="repo-tree">
          <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter files" aria-label="Filter files" />
          <div className="repo-scroll">{branch(nodes, 0)}</div>
        </div>
        <div className="repo-code">{file ? <>
          <div className="repo-code-title"><button className="repo-back" onClick={() => setFile(null)}>‹ Files</button><b>{file.path}</b><span>{file.total} lines</span>
            <button onClick={() => copyText(file.content.replace(/^ *\d+: ?/gm, "")).then(() => setNotice("Copied."), fail)}>Copy</button></div>
          <div className="repo-scroll">
            {file.start > 1 && <button onClick={() => void more(true)}>Show earlier lines</button>}
            <pre>{file.content.split("\n").map((line, i) => <span key={file.start + i} className={file.start + i === mark ? "mark" : ""}
              ref={file.start + i === mark ? (el) => el?.scrollIntoView({ block: "center" }) : undefined}>{line + "\n"}</span>)}</pre>
            {file.end < file.total && <button onClick={() => void more(false)}>Show more ({file.total - file.end} lines left)</button>}
          </div>
        </> : <p className="system-muted">Pick a file to read it.</p>}</div>
      </div>}

      {tab === "search" && <div className="repo-panel">
        <form className="repo-row" onSubmit={search}><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find text in every file" aria-label="Search text" /><button disabled={query.trim().length < 2}>Search</button></form>
        {hits && <p className="system-muted">{hits.list.length ? `${hits.list.length} match(es)${hits.more ? ", showing the first 200" : ""}` : "No matches."}</p>}
        {hits?.list.map((h, i) => hit(h, i))}
      </div>}

      {tab === "symbols" && <div className="repo-panel">
        <form className="repo-row" onSubmit={findSymbols}><input value={symbolQuery} onChange={(e) => setSymbolQuery(e.target.value)} placeholder="Function or class name" aria-label="Symbol name" /><button>Find</button></form>
        {symbols && <p className="system-muted">{symbols.title ? <>Where <code>{symbols.title}</code> is used: {symbols.list.length} line(s). <button className="repo-link" onClick={() => void findSymbols()}>Back to definitions</button></>
          : symbols.list.length ? `${symbols.list.length} definition(s)${symbols.more ? ", showing the first 1000" : ""}` : "No definitions found."}</p>}
        {symbols?.list.slice(0, 300).map((h, i) => hit(h, i, h.name ? <button onClick={() => void whereUsed(h.name!)}>Find where used</button> : null))}
        {(symbols?.list.length ?? 0) > 300 && <p className="system-muted">Type part of a name to narrow the list.</p>}
      </div>}

      {tab === "map" && <div className="repo-panel">
        {!map ? <p className="system-muted">Mapping…</p> : <>
          {!!map.key_files.length && <><h3>Key files</h3>{map.key_files.map((k) => hit({ path: k.path, line: 1, name: k.path.split("/").pop(), snippet: k.category }, 0, <small>{k.category}</small>))}</>}
          {!!map.docker_services.length && <><h3>Docker services</h3>{map.docker_services.map((s, i) => hit({ ...s }, i))}</>}
          {!!map.routes.length && <><h3>Web routes ({map.routes.length})</h3>{map.routes.slice(0, 100).map((r, i) => hit({ path: r.file, line: r.line, name: `${r.method} ${r.path}` }, i))}</>}
          {!!map.dependency_edges.length && <><h3>Which files import which</h3>{map.dependency_edges.slice(0, 150).map((d, i) => <p className="repo-edge" key={i}><button className="repo-link" onClick={() => void show(d.from)}>{d.from}</button> → <button className="repo-link" onClick={() => void show(d.to)}>{d.to}</button></p>)}</>}
          {!map.key_files.length && !map.routes.length && !map.dependency_edges.length && <p className="system-muted">Nothing to map in this repository.</p>}
        </>}
      </div>}

      {tab === "ask" && <div className="repo-panel">
        {!turns.length && !asking && <div className="repo-starters">
          <button onClick={() => void ask("Explain what this project does and how it is organized.")}>Explain this project</button>
          <button onClick={() => void ask("Give an architecture overview: the entry points, main parts, data storage, dependencies and how they communicate.")}>Architecture overview</button>
          <button onClick={() => void ask("How do I run this project? Use the manifests, scripts and README.")}>How do I run it?</button>
        </div>}
        {turns.map((t, i) => <div key={t.id ?? i}>{reply(t, <>
          {!!t.warnings?.length && <details className="repo-warning"><summary>{t.warnings.length} reference(s) couldn't be checked</summary>{t.warnings.map((w) => <p key={w}>{w}</p>)}</details>}
          {!!t.sources.length && <details><summary>Code given to the model ({t.sources.length})</summary>{t.sources.map((s, n) => <button className="repo-link" key={n} onClick={() => void show(s.title, s.line_start)}>{s.title}:{s.line_start}-{s.line_end}</button>)}</details>}
          <small className="system-muted">{t.model}</small>
        </>)}</div>)}
        {asking && reply(asking)}
        <form className="repo-ask" onSubmit={(e) => { e.preventDefault(); void ask(question); }}>
          <textarea rows={2} maxLength={8000} value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="Question"
            placeholder={turns.length ? "Ask a follow-up" : "Ask about this code"}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(question); } }} />
          {asking ? <button type="button" onClick={() => stop.current?.abort()}>Stop</button> : <button className="primary" disabled={!question.trim()}>Ask</button>}
          {!!turns.length && !asking && <button type="button" onClick={() => setTurns([])}>New topic</button>}
        </form>
        {!!history.length && <details className="repo-history"><summary>Earlier questions ({history.length})</summary>
          {history.map((t) => <div key={t.id} className="repo-hit"><button disabled={!!asking} onClick={() => setTurns([t])}><b>{t.question}</b></button><button aria-label={`Delete ${t.question}`} onClick={() => void forget(t)}>Delete</button></div>)}
        </details>}
      </div>}
    </>}
    {adding && <AddRepository admin={admin} projects={projects} onClose={() => setAdding(false)} onAdded={(id) => { setAdding(false); setTab("files"); setNotice("Repository added."); void refresh(id).catch(fail); }} />}
  </div>;
}
