import { FormEvent, useEffect, useMemo, useState } from "react";

type Project = { id: number; name: string };
type PreviewItem = {
  external_id: string; title: string; at: string | null; message_count: number;
  attachment_count: number; snippet: string; duplicate: boolean;
};
type Preview = {
  job_id: string; provider: string; filename: string; total_conversations: number;
  total_messages: number; attachment_references: number; new_conversations: number;
  duplicates: number; notes: string[]; max_upload_mb: number;
};
type HistoryItem = {
  id: number; provider: string; filename: string; total_conversations: number;
  imported_conversations: number; skipped_duplicates: number; messages_imported: number;
  notes: string[]; created_at: string;
};

type SelectionMode = "all-new" | "none" | "custom";

async function request(path: string, body?: FormData | object, method = "GET") {
  const form = body instanceof FormData;
  const response = await fetch("/api" + path, {
    method: body === undefined ? method : method === "GET" ? "POST" : method,
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    headers: body === undefined || form ? undefined : { "Content-Type": "application/json" },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return response;
}

function providerName(provider: string) {
  return ({ chatgpt: "ChatGPT", claude: "Claude", gemini: "Gemini", generic: "Generic JSON", eshu: "Eshu backup" } as Record<string, string>)[provider] || provider;
}

const SOURCES: Record<string, { label: string; help: string; link?: string; accept: string }> = {
  auto: { label: "Detect automatically", help: "Choose a service here to see how to get your export from it.", accept: ".zip,.tgz,.tar.gz,.json,.jsonl,.html" },
  chatgpt: { label: "ChatGPT", help: "In ChatGPT, open Settings, Data Controls, then Export data. Add the ZIP you receive.", link: "https://help.openai.com/en/articles/7260999-how-do-i-export-my-chatgpt-history-and-data", accept: ".zip,.json" },
  claude: { label: "Claude", help: "In Claude, request a data export from Settings. Add the ZIP or conversations file you receive.", accept: ".zip,.json" },
  gemini: { label: "Gemini", help: "Use Google Takeout and export your Gemini Apps activity.", link: "https://support.google.com/accounts/answer/3024190", accept: ".zip,.tgz,.tar.gz,.json,.html" },
  eshu: { label: "Eshu export", help: "Brings over chats and messages only, from an Eshu personal export ZIP.", accept: ".zip" },
  generic: { label: "Other", help: "Common JSON or JSONL conversation exports.", accept: ".zip,.json,.jsonl" },
};

function dateLabel(value: string | null) {
  if (!value) return "Date unavailable";
  const parsed = new Date(value.replace(" ", "T") + (value.endsWith("Z") ? "" : "Z"));
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString();
}

export default function ImportManager({ projects }: { projects: Project[] }) {
  const [provider, setProvider] = useState("auto");
  const [file, setFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [items, setItems] = useState<PreviewItem[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [selectionMode, setSelectionMode] = useState<SelectionMode>("all-new");
  const [excludedIds, setExcludedIds] = useState<Set<string>>(new Set());
  const [includedIds, setIncludedIds] = useState<Set<string>>(new Set());
  const [projectId, setProjectId] = useState("");
  const [suggestMemories, setSuggestMemories] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [loadingItems, setLoadingItems] = useState(false);
  const [dragging, setDragging] = useState(false);
  const pageSize = 50;

  async function loadHistory() {
    try { setHistory(await (await request("/imports/history")).json()); }
    catch { /* history is supplementary; do not hide the importer if it fails */ }
  }

  useEffect(() => { loadHistory(); }, []);
  useEffect(() => {
    const block = (event: DragEvent) => event.preventDefault();
    window.addEventListener("dragover", block); window.addEventListener("drop", block);
    return () => { window.removeEventListener("dragover", block); window.removeEventListener("drop", block); };
  }, []);

  async function loadPage(jobId: string, nextOffset = offset, nextQuery = query, nextFilter = filter) {
    setLoadingItems(true);
    try {
      const params = new URLSearchParams({ offset: String(nextOffset), limit: String(pageSize), q: nextQuery, status: nextFilter });
      const data = await (await request(`/imports/previews/${jobId}?${params}`)).json();
      setItems(data.items || []); setTotal(Number(data.total || 0)); setOffset(Number(data.offset || 0));
    } catch (value) { setError((value as Error).message); }
    finally { setLoadingItems(false); }
  }

  useEffect(() => {
    if (!preview) return;
    const timer = window.setTimeout(() => loadPage(preview.job_id, 0, query, filter), 160);
    return () => window.clearTimeout(timer);
  }, [preview?.job_id, query, filter]);

  async function scanExport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) { setError("Choose an export file first."); return; }
    setBusy(true); setError(""); setStatus("Uploading and scanning the export…");
    try {
      const form = new FormData(); form.append("file", file);
      const data: Preview = await (await request(`/imports/${provider}/preview`, form)).json();
      setPreview(data); setSelectionMode("all-new"); setExcludedIds(new Set()); setIncludedIds(new Set());
      setOffset(0); setQuery(""); setFilter("all"); setStatus(`Found ${data.total_conversations.toLocaleString()} conversations in ${data.filename}.`);
      setFile(null); setFileInputKey((value) => value + 1);
      await loadHistory();
    } catch (value) { setError((value as Error).message); setStatus(""); }
    finally { setBusy(false); }
  }

  const selectedCount = useMemo(() => {
    if (!preview) return 0;
    if (selectionMode === "all-new") return Math.max(0, preview.new_conversations - excludedIds.size);
    if (selectionMode === "custom") return includedIds.size;
    return 0;
  }, [preview, selectionMode, excludedIds, includedIds]);

  function isSelected(item: PreviewItem) {
    if (item.duplicate) return false;
    if (selectionMode === "all-new") return !excludedIds.has(item.external_id);
    if (selectionMode === "custom") return includedIds.has(item.external_id);
    return false;
  }

  function toggleItem(item: PreviewItem) {
    if (item.duplicate) return;
    const checked = isSelected(item);
    if (selectionMode === "all-new") {
      setExcludedIds((current) => { const next = new Set(current); checked ? next.add(item.external_id) : next.delete(item.external_id); return next; });
    } else {
      setSelectionMode("custom");
      setIncludedIds((current) => { const next = new Set(current); checked ? next.delete(item.external_id) : next.add(item.external_id); return next; });
    }
  }

  function selectAllNew() { setSelectionMode("all-new"); setExcludedIds(new Set()); setIncludedIds(new Set()); }
  function deselectAll() { setSelectionMode("none"); setExcludedIds(new Set()); setIncludedIds(new Set()); }

  async function commitImport() {
    if (!preview || selectedCount === 0) return;
    setBusy(true); setError(""); setStatus("Importing selected conversations…");
    try {
      const body = {
        job_id: preview.job_id,
        project_id: projectId ? Number(projectId) : null,
        select_all_new: selectionMode === "all-new",
        include_ids: selectionMode === "custom" ? Array.from(includedIds) : [],
        exclude_ids: selectionMode === "all-new" ? Array.from(excludedIds) : [],
        suggest_memories: suggestMemories,
      };
      const result = await (await request("/imports/commit", body)).json();
      setStatus(`Imported ${result.imported_chats} conversations and ${result.imported_messages} messages. Skipped ${result.skipped_duplicates} duplicates.`);
      setPreview(null); setItems([]); setFile(null); setSelectionMode("all-new"); setExcludedIds(new Set()); setIncludedIds(new Set());
      await loadHistory();
    } catch (value) { setError((value as Error).message); setStatus(""); }
    finally { setBusy(false); }
  }

  async function cancelPreview() {
    if (!preview) return;
    try { await request(`/imports/previews/${preview.job_id}`, undefined, "DELETE"); }
    catch { /* allow local reset even if the preview expired */ }
    setPreview(null); setItems([]); setFile(null); setFileInputKey((value) => value + 1); setStatus("Import preview discarded."); setError("");
  }

  const page = Math.floor(offset / pageSize) + 1;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <section className="ai-import-page">
      <header className="ai-import-header">
        <div><h2>Import from another AI</h2><p>Bring your conversations into Eshu. Review the export before anything is written to your chat history.</p></div>
        <span className="ai-import-local-badge">Private account import</span>
      </header>

      {!preview && <form className="ai-import-panel" onSubmit={scanExport}>
        <div className="ai-import-step-title"><span>1</span><div><h3>Add your export file</h3><p>Nothing is added to your chats until you review it.</p></div></div>
        <label className={`ai-import-dropzone ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => { event.preventDefault(); setDragging(false); setError(""); setFile(event.dataTransfer.files[0] || null); }}>
          <span className="ai-import-upload-icon">⇧</span>
          <strong>{file ? file.name : "Drop your export here, or click to choose it"}</strong>
          <small>{file ? `${(file.size / (1024 * 1024)).toFixed(1)} MB` : "ZIP, TGZ, JSON or HTML, up to 250 MB"}</small>
          <input key={fileInputKey} type="file" hidden accept={SOURCES[provider].accept} onChange={(event) => setFile(event.target.files?.[0] || null)} />
        </label>
        <label className="ai-import-source">Where is it from?
          <select value={provider} onChange={(event) => setProvider(event.target.value)}>
            {Object.entries(SOURCES).map(([id, source]) => <option key={id} value={id}>{source.label}</option>)}
          </select>
        </label>
        <p className="ai-import-limit">{SOURCES[provider].help} {SOURCES[provider].link && <a href={SOURCES[provider].link} target="_blank" rel="noreferrer">Instructions</a>}</p>
        <p className="ai-import-limit">Moving your Eshu data, for example from the Docker version? <button type="button" className="link-button" onClick={() => window.dispatchEvent(new CustomEvent("eshu-settings", { detail: "General" }))}>Restore a backup in General</button></p>
        <button className="ai-import-primary" type="submit" disabled={!file || busy}>{busy ? "Scanning export…" : "Scan and preview export"}</button>
      </form>}

      {preview && <div className="ai-import-panel">
        <div className="ai-import-step-title"><span>2</span><div><h3>Review conversations</h3><p>{providerName(preview.provider)} · {preview.filename}</p></div></div>
        <div className="ai-import-stats">
          <div><strong>{preview.total_conversations.toLocaleString()}</strong><small>Conversations found</small></div>
          <div><strong>{preview.total_messages.toLocaleString()}</strong><small>Messages found</small></div>
          <div><strong>{preview.new_conversations.toLocaleString()}</strong><small>New conversations</small></div>
          <div><strong>{preview.duplicates.toLocaleString()}</strong><small>Existing duplicates</small></div>
        </div>
        <div className="ai-import-controls">
          <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search conversation titles and messages…" aria-label="Search imported conversations" />
          <select value={filter} onChange={(event) => setFilter(event.target.value)} aria-label="Filter import preview">
            <option value="all">All conversations</option><option value="new">New only</option><option value="duplicates">Duplicates only</option>
          </select>
        </div>
        <div className="ai-import-bulk-row">
          <div><b>{selectedCount.toLocaleString()} selected</b><small>Duplicates are excluded automatically.</small></div>
          <div><button type="button" onClick={selectAllNew}>Select all new</button><button type="button" onClick={deselectAll}>Deselect all</button></div>
        </div>
        <div className="ai-import-list" aria-live="polite">
          {loadingItems ? <p className="ai-import-empty">Loading conversations…</p> : items.length === 0 ? <p className="ai-import-empty">No conversations match this filter.</p> : items.map((item) =>
            <label key={item.external_id} className={`ai-import-item ${item.duplicate ? "duplicate" : ""}`}>
              <input type="checkbox" checked={isSelected(item)} disabled={item.duplicate} onChange={() => toggleItem(item)} />
              <span className="ai-import-item-content"><b>{item.title}</b><small>{dateLabel(item.at)} · {item.message_count} messages{item.attachment_count ? ` · ${item.attachment_count} attachment references` : ""}</small><span>{item.snippet || "No text preview available"}</span></span>
              {item.duplicate && <em>Already imported</em>}
            </label>)}
        </div>
        <div className="ai-import-pagination">
          <span>Page {page} of {pages} · {total.toLocaleString()} results</span>
          <div><button type="button" disabled={offset <= 0 || loadingItems} onClick={() => loadPage(preview.job_id, Math.max(0, offset - pageSize))}>Previous</button><button type="button" disabled={offset + pageSize >= total || loadingItems} onClick={() => loadPage(preview.job_id, offset + pageSize)}>Next</button></div>
        </div>
        <div className="ai-import-options">
          <label><input type="checkbox" checked={!!projectId} onChange={(event) => setProjectId(event.target.checked ? (projects[0] ? String(projects[0].id) : "") : "")} /> Assign imported chats to a project</label>
          <select value={projectId} onChange={(event) => setProjectId(event.target.value)} disabled={!projectId && !projects.length} aria-label="Import destination project">
            <option value="">No project</option>{projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
          <label><input type="checkbox" checked={suggestMemories} onChange={(event) => setSuggestMemories(event.target.checked)} /> Generate memory suggestions from selected conversations</label>
          <small>Memory suggestions are queued for review; they are not saved automatically.</small>
        </div>
        {preview.notes.length > 0 && <div className="ai-import-warnings"><b>Import notes</b>{preview.notes.map((item, index) => <p key={index}>{item}</p>)}</div>}
        <div className="ai-import-footer-actions"><button type="button" onClick={cancelPreview} disabled={busy}>Discard preview</button><button type="button" className="ai-import-primary" onClick={commitImport} disabled={busy || selectedCount === 0}>{busy ? "Importing…" : `Import ${selectedCount.toLocaleString()} conversations`}</button></div>
        <p className="ai-import-attachment-note">Attachments are shown as references when the provider export identifies them. Binary attachments are not rehydrated into live files unless the export includes a supported, safely mappable asset.</p>
      </div>}

      {history.length > 0 && <div className="ai-import-panel">
        <div className="ai-import-step-title"><span>3</span><div><h3>Import history</h3><p>Your 50 most recent import batches.</p></div></div>
        <div className="ai-import-history">
          {history.map((item) => <div key={item.id}><span><b>{providerName(item.provider)}</b><small>{item.filename} · {dateLabel(item.created_at)}</small></span><strong>{item.imported_conversations} imported</strong><small>{item.skipped_duplicates} duplicates · {item.messages_imported} messages</small></div>)}
        </div>
      </div>}
      {status && <p className="ai-import-status" role="status">{status}</p>}
      {error && <p className="ai-import-error" role="alert">{error}</p>}
    </section>
  );
}
