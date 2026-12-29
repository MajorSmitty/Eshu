import { useEffect, useMemo, useState } from "react";

type SearchType = "all" | "conversation" | "project" | "file" | "document" | "note" | "repository" | "repository_file" | "skill" | "prompt" | "memory";
type Result = {
  type: Exclude<SearchType, "all">; id: number; title: string; snippet: string; updated_at?: string | null;
  chat_id?: number; source?: "browser" | "discord"; discord_conversation_id?: number; project_id?: number | null; repository_id?: number; repository_name?: string; path?: string; description?: string; mode?: string;
};
const FILTERS: { value: SearchType; label: string }[] = [
  { value: "all", label: "Everything" }, { value: "conversation", label: "Conversations" }, { value: "file", label: "Brain" },
  { value: "project", label: "Projects" }, { value: "document", label: "Documents" }, { value: "note", label: "Notes" },
  { value: "repository", label: "Repositories" }, { value: "repository_file", label: "Code files" }, { value: "skill", label: "Skills" },
  { value: "prompt", label: "Prompts" }, { value: "memory", label: "Memories" },
];
const LABELS: Record<Result["type"], string> = {
  conversation: "Conversation", project: "Project", file: "Library file", document: "Project document", note: "Note",
  repository: "Repository", repository_file: "Repository file", skill: "Skill", prompt: "Prompt", memory: "Memory",
};
const ICONS: Record<Result["type"], string> = {
  conversation: "◷", project: "▦", file: "▤", document: "▧", note: "✎", repository: "⌘", repository_file: "{ }", skill: "✧", prompt: "☷", memory: "◇",
};

export default function UniversalSearch({ onOpenChat, onNavigate }: {
  onOpenChat: (id: number) => void;
  onNavigate: (destination: "files" | "projects" | "skills" | "repositories" | "prompts" | "discord", result: Result) => void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<SearchType>("all");
  const [results, setResults] = useState<Result[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Result | null>(null);

  useEffect(() => {
    const term = query.trim();
    if (term.length < 2) { setResults([]); setTotal(0); setLoading(false); setError(""); return; }
    let live = true;
    const controller = new AbortController();
    setLoading(true); setError("");
    const timer = window.setTimeout(() => {
      fetch(`/api/universal-search?q=${encodeURIComponent(term)}&type=${filter}&limit=60`, { signal: controller.signal })
        .then(async (response) => {
          if (!response.ok) { const data = await response.json().catch(() => null); throw new Error(data?.detail || `Search failed (${response.status})`); }
          return response.json();
        })
        .then((data) => { if (live) { setResults(data.results || []); setTotal(data.total || 0); } })
        .catch((reason) => { if (live && reason.name !== "AbortError") setError(reason.message || "Search failed"); })
        .finally(() => { if (live) setLoading(false); });
    }, 220);
    return () => { live = false; window.clearTimeout(timer); controller.abort(); };
  }, [query, filter]);

  const counts = useMemo(() => results.reduce<Record<string, number>>((acc, item) => { acc[item.type] = (acc[item.type] || 0) + 1; return acc; }, {}), [results]);
  function open(result: Result) {
    setSelected(result);
    if (result.type === "conversation" && result.source === "discord") onNavigate("discord", result);
    else if (result.type === "conversation") onOpenChat(result.chat_id || result.id);
    else if (result.type === "file") onNavigate("files", result);
    else if (result.type === "skill") onNavigate("skills", result);
    else if (result.type === "repository" || result.type === "repository_file") onNavigate("repositories", result);
    else if (result.type === "prompt") onNavigate("prompts", result);
    else if (result.type === "project" || result.type === "document" || result.type === "note" || result.type === "memory") onNavigate("projects", result);
    else onNavigate("projects", result);
  }

  return <section className="universal-search-page">
    <div className="universal-search-heading">
      <div><h2>Universal Search</h2><p>Search conversations, messages, files, projects, repositories, skills, notes, and knowledge in one place.</p></div>
      <span className="search-local-badge">Private workspace search</span>
    </div>
    <label className="universal-search-input"><span aria-hidden="true">⌕</span><input autoFocus type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search everything in Eshu…" aria-label="Search everything in Eshu" /><kbd>2+ characters</kbd></label>
    <div className="universal-search-filters" role="group" aria-label="Filter search results">
      {FILTERS.map((item) => <button key={item.value} className={filter === item.value ? "active" : ""} onClick={() => setFilter(item.value)}>{item.label}{item.value === "all" ? "" : counts[item.value] ? ` · ${counts[item.value]}` : ""}</button>)}
    </div>
    <div className="universal-search-summary" aria-live="polite">{query.trim().length < 2 ? "Enter at least two characters to search." : loading ? "Searching your workspace…" : error ? error : `${total} result${total === 1 ? "" : "s"}${total > results.length ? ` · showing ${results.length}` : ""}`}</div>
    <div className="universal-search-results">
      {results.map((result) => <button className="universal-search-result" key={`${result.type}-${result.id}`} onClick={() => open(result)}>
        <span className="universal-search-result-icon" aria-hidden="true">{ICONS[result.type]}</span>
        <span className="universal-search-result-main"><span className="universal-search-result-title">{result.title}</span><span className="universal-search-result-snippet">{result.snippet || result.description || "No preview available."}</span><span className="universal-search-result-meta">{LABELS[result.type]}{result.source === "discord" ? " · Discord" : ""}{result.repository_name ? ` · ${result.repository_name}` : ""}{result.mode ? ` · ${result.mode}` : ""}{result.updated_at ? ` · ${new Date(result.updated_at).toLocaleDateString()}` : ""}</span></span>
        <span className="universal-search-result-arrow" aria-hidden="true">↗</span>
      </button>)}
      {query.trim().length >= 2 && !loading && !error && results.length === 0 && <div className="universal-search-empty"><b>No results found</b><span>Try a shorter phrase or switch the filter to Everything.</span></div>}
    </div>
    {selected && <p className="universal-search-hint">Selected: {selected.title}</p>}
  </section>;
}
