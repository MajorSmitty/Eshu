import Encyclopedia from "./Encyclopedia";
import { ChangeEvent, DragEvent as ReactDragEvent, useEffect, useMemo, useRef, useState } from "react";

type Collection = {
  id: number;
  name: string;
  knowledge_enabled: boolean;
  file_count: number;
  included_count: number;
  created_at: string;
};
type LibraryFile = {
  id: number;
  name: string;
  extension: string;
  size_bytes: number;
  characters: number;
  word_count: number;
  page_count: number | null;
  extraction_note: string;
  knowledge_enabled: boolean;
  collection_id: number | null;
  collection_name: string | null;
  created_at: string;
};
type KnowledgePreferences = {
  enabled: boolean;
  use_memories: boolean;
  use_notes: boolean;
  use_project_docs: boolean;
  use_library_files: boolean;
  use_chat_history: boolean;
  max_results: number;
  min_score: number;
};
type Preview = { name: string; text: string; characters: number; truncated: boolean };
type ActiveCollection = "all" | "unfiled" | number;

const DEFAULT_PREFS: KnowledgePreferences = {
  enabled: true, use_memories: true, use_notes: true, use_project_docs: true,
  use_library_files: true, use_chat_history: true, max_results: 8, min_score: 0.1,
};

async function request(path: string, body?: unknown, method = "POST") {
  const isForm = body instanceof FormData;
  const options: RequestInit = {};
  if (body !== undefined || method !== "POST") options.method = method;
  if (body !== undefined) {
    options.body = isForm ? body : JSON.stringify(body);
    if (!isForm) options.headers = { "Content-Type": "application/json" };
  }
  const response = await fetch("/api" + path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return response;
}

const TYPES = [".pdf", ".docx", ".epub", ".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml", ".log"];
const SKIP_FOLDERS = ["node_modules", "__pycache__", "venv", "dist", "build"];

function bytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

export default function FilesSettings() {
  const input = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const stop = useRef(false);
  const [progress, setProgress] = useState("");
  const [dragging, setDragging] = useState(false);
  const [files, setFiles] = useState<LibraryFile[]>([]);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [unfiledCount, setUnfiledCount] = useState(0);
  const [prefs, setPrefs] = useState<KnowledgePreferences>(DEFAULT_PREFS);
  const [stats, setStats] = useState({ files: 0, characters: 0, included: 0 });
  const [maxFileMb, setMaxFileMb] = useState(100);
  const [maxZipMb, setMaxZipMb] = useState(250);
  const [maxFiles, setMaxFiles] = useState(100);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newCollectionName, setNewCollectionName] = useState("");
  const [filter, setFilter] = useState("");
  const [activeCollection, setActiveCollection] = useState<ActiveCollection>("all");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewing, setPreviewing] = useState<number | null>(null);

  async function refresh() {
    const [library, knowledge, collectionData] = await Promise.all([
      request("/library/files").then((r) => r.json()),
      request("/knowledge/settings").then((r) => r.json()),
      request("/library/files/collections").then((r) => r.json()),
    ]);
    setFiles(library.files || []);
    setStats(library.stats || { files: 0, characters: 0, included: 0 });
    setMaxFileMb(library.max_file_mb || 100);
    setMaxZipMb(library.max_zip_mb || 250);
    setMaxFiles(library.max_files || 100);
    setPrefs({ ...DEFAULT_PREFS, ...(knowledge.settings || {}) });
    setCollections(collectionData.collections || []);
    setUnfiledCount(Number(collectionData.unfiled_count || 0));
    if (typeof activeCollection === "number" && !(collectionData.collections || []).some((item: Collection) => item.id === activeCollection)) {
      setActiveCollection("unfiled");
    }
  }

  useEffect(() => {
    refresh().catch((error) => setStatus(error.message)).finally(() => setLoading(false));
    // Initial load only; refresh is called explicitly after mutations.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeCollectionItem = typeof activeCollection === "number"
    ? collections.find((collection) => collection.id === activeCollection) || null
    : null;
  const activeTitle = activeCollection === "all" ? "All files"
    : activeCollection === "unfiled" ? "Unfiled files" : (activeCollectionItem?.name || "Collection");

  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return files.filter((file) => {
      const inCollection = activeCollection === "all"
        || (activeCollection === "unfiled" ? file.collection_id === null : file.collection_id === activeCollection);
      const matches = !q || file.name.toLowerCase().includes(q)
        || file.extension.includes(q) || (file.collection_name || "").toLowerCase().includes(q);
      return inCollection && matches;
    });
  }, [files, filter, activeCollection]);

  async function addFiles(picked: File[], collectionId: number | null, destination: string, skipped = "") {
    setUploading(true); setStatus(""); stop.current = false;
    let added = 0, duplicates = 0;
    const failed: string[] = [];
    try {
      for (const [index, file] of picked.entries()) {
        if (stop.current) break;
        setProgress(`Adding ${index + 1} of ${picked.length}: ${file.name}`);
        const form = new FormData();
        form.append("file", file);
        if (collectionId !== null) form.append("collection_id", String(collectionId));
        try {
          await request("/library/files", form);
          added++;
        } catch (error) {
          const message = (error as Error).message;
          if (message.includes("already in the Brain")) duplicates++;
          else failed.push(`${file.name}: ${message}`);
        }
      }
      await refresh();
      setStatus([
        `Added ${added} file${added === 1 ? "" : "s"} to ${destination}.`,
        duplicates ? `${duplicates} already in the Brain.` : "",
        stop.current ? "Stopped early." : "",
        skipped,
        ...failed.slice(0, 3),
        failed.length > 3 ? `And ${failed.length - 3} more couldn't be added.` : "",
      ].filter(Boolean).join(" "));
    } catch (error) {
      setStatus((error as Error).message);
    } finally {
      setUploading(false); setProgress("");
      if (input.current) input.current.value = "";
      if (folderInput.current) folderInput.current.value = "";
    }
  }

  const currentId = typeof activeCollection === "number" ? activeCollection : null;
  const currentName = activeCollectionItem?.name || "the Brain";

  function upload(event: ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(event.target.files || []);
    if (picked.length) void addFiles(picked, currentId, currentName);
  }

  function drop(event: ReactDragEvent) {
    event.preventDefault(); setDragging(false);
    if (uploading) return;
    const picked = Array.from(event.dataTransfer.files);
    const usable = picked.filter((file) => [...TYPES, ".zip"].some((type) => file.name.toLowerCase().endsWith(type)));
    if (!usable.length) { setStatus("None of those can be added. To add a folder, use Add a folder."); return; }
    const other = picked.length - usable.length;
    void addFiles(usable, currentId, currentName, other ? `Skipped ${other} unsupported.` : "");
  }

  async function addFolder(event: ChangeEvent<HTMLInputElement>) {
    const all = Array.from(event.target.files || []);
    event.target.value = "";
    if (!all.length) return;
    const folder = (all[0].webkitRelativePath.split("/")[0] || "Folder").slice(0, 60);
    const usable = all.filter((file) => {
      const parts = file.webkitRelativePath.split("/").slice(1);
      return TYPES.some((type) => file.name.toLowerCase().endsWith(type))
        && file.size <= maxFileMb * 1024 * 1024
        && !parts.some((part) => part.startsWith(".") || part.startsWith("~$") || SKIP_FOLDERS.includes(part));
    }).sort((a, b) => a.webkitRelativePath.localeCompare(b.webkitRelativePath));
    const room = Math.max(0, maxFiles - files.length);
    const picked = usable.slice(0, room);
    if (!picked.length) {
      setStatus(room ? `No documents Eshu can read were found in “${folder}”.` : `The Brain is full (${maxFiles} files).`);
      return;
    }
    const target = activeCollectionItem?.name || folder;
    const over = usable.length - picked.length;
    const other = all.length - usable.length;
    if (!window.confirm(`Add ${picked.length} document${picked.length === 1 ? "" : "s"} from “${folder}” to the “${target}” collection?`
      + (over ? `\n\n${over} more won't fit in the ${maxFiles} file limit.` : ""))) return;
    let id = currentId;
    if (id === null) {
      id = collections.find((item) => item.name.toLowerCase() === folder.toLowerCase())?.id ?? null;
      if (id === null) {
        try {
          const data = await request("/library/files/collections", { name: folder }).then((r) => r.json());
          id = Number(data.collection.id);
        } catch (error) { setStatus((error as Error).message); return; }
      }
      setActiveCollection(id);
    }
    const skipped = [over ? `${over} didn't fit.` : "", other ? `Skipped ${other} unsupported, hidden or oversized.` : ""].filter(Boolean).join(" ");
    await addFiles(picked, id, target, skipped);
  }

  useEffect(() => {
    // A file dropped outside the box must not replace the app with that file.
    const block = (event: DragEvent) => event.preventDefault();
    window.addEventListener("dragover", block); window.addEventListener("drop", block);
    return () => { window.removeEventListener("dragover", block); window.removeEventListener("drop", block); stop.current = true; };
  }, []);

  async function createCollection() {
    const name = newCollectionName.trim();
    if (!name) { setStatus("Enter a name for the collection."); return; }
    setCreating(true); setStatus("");
    try {
      const data = await request("/library/files/collections", { name }).then((r) => r.json());
      await refresh();
      setActiveCollection(Number(data.collection.id));
      setNewCollectionName("");
      setStatus(`Created collection “${name}”.`);
    } catch (error) { setStatus((error as Error).message); }
    finally { setCreating(false); }
  }

  async function renameCollection() {
    if (!activeCollectionItem) return;
    const proposed = window.prompt("Rename this collection:", activeCollectionItem.name);
    if (proposed === null) return;
    const name = proposed.trim();
    if (!name) { setStatus("Collection names cannot be empty."); return; }
    setStatus("");
    try {
      await request(`/library/files/collections/${activeCollectionItem.id}`, { name }, "PATCH");
      await refresh();
      setStatus(`Renamed collection to “${name}”.`);
    } catch (error) { setStatus((error as Error).message); }
  }

  async function toggleCollection(collection: Collection) {
    setStatus("");
    try {
      await request(`/library/files/collections/${collection.id}`, { knowledge_enabled: !collection.knowledge_enabled }, "PATCH");
      await refresh();
    } catch (error) { setStatus((error as Error).message); }
  }

  async function deleteCollection() {
    if (!activeCollectionItem) return;
    const ok = window.confirm(`Delete the “${activeCollectionItem.name}” collection? Its ${activeCollectionItem.file_count} file(s) will be moved to Unfiled. The files and their text will not be deleted.`);
    if (!ok) return;
    setStatus("");
    try {
      await request(`/library/files/collections/${activeCollectionItem.id}`, undefined, "DELETE");
      setActiveCollection("unfiled");
      await refresh();
      setStatus("Collection deleted. Its files were preserved in Unfiled.");
    } catch (error) { setStatus((error as Error).message); }
  }

  async function moveFile(file: LibraryFile, destination: string) {
    const collection_id = destination === "unfiled" ? null : Number(destination);
    setStatus("");
    try {
      await request(`/library/files/${file.id}/collection`, { collection_id }, "PATCH");
      await refresh();
      setStatus(`Moved “${file.name}” to ${destination === "unfiled" ? "Unfiled" : collections.find((item) => item.id === collection_id)?.name || "the selected collection"}.`);
    } catch (error) { setStatus((error as Error).message); }
  }

  async function saveGlobalPreference() {
    setSaving(true); setStatus("");
    try {
      await request("/knowledge/settings", prefs);
      setStatus(prefs.use_library_files ? "Eshu will use the Brain." : "Brain turned off. Your files are still stored.");
      await refresh();
    } catch (error) { setStatus((error as Error).message); }
    finally { setSaving(false); }
  }

  async function toggleFile(file: LibraryFile) {
    setStatus("");
    try {
      await request(`/library/files/${file.id}/knowledge`, { enabled: !file.knowledge_enabled });
      await refresh();
    } catch (error) { setStatus((error as Error).message); }
  }

  async function deleteFile(file: LibraryFile) {
    if (!window.confirm(`Permanently delete “${file.name}” from the Brain?`)) return;
    setStatus("");
    try {
      await request(`/library/files/${file.id}`, undefined, "DELETE");
      if (preview?.name === file.name) setPreview(null);
      await refresh();
      setStatus(`Deleted ${file.name}.`);
    } catch (error) { setStatus((error as Error).message); }
  }

  async function showPreview(file: LibraryFile) {
    setPreviewing(file.id); setStatus("");
    try {
      const data = await request(`/library/files/${file.id}/preview`).then((r) => r.json());
      setPreview(data);
    } catch (error) { setStatus((error as Error).message); }
    finally { setPreviewing(null); }
  }

  return (
    <section className="file-library-page">
      <div className="file-library-heading">
        <div>
          <h2>Brain</h2>
          <p>Add books and documents to widen what your local AI knows. When you ask a question, Eshu looks through them and gives the model the most relevant passages.</p>
        </div>
        <span className="file-library-badge"><i /> Your knowledge</span>
      </div>

      <div className="file-library-stats">
        <div><strong>{stats.files}</strong><span>Files</span></div>
        <div><strong>{stats.included}</strong><span>In use</span></div>
        <div><strong>{stats.characters.toLocaleString()}</strong><span>Characters of text</span></div>
        <div><strong>{collections.length}</strong><span>Collections</span></div>
      </div>

      <Encyclopedia />

      <div className="file-library-panel">
        <div className="file-library-panel-title">
          <div><h3>Add knowledge</h3><p>A coding book, a marketing e-book, your own notes: anything with readable text.</p></div>
        </div>
        <div className={`file-library-upload-box ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }}
          onDrop={drop}>
          <div className="file-library-upload-icon">⇧</div>
          <strong>Drop files here</strong>
          <span>PDF, EPUB e-books, Word (.docx), text, Markdown, CSV, JSON, HTML, XML, YAML and code ZIPs</span>
          <div className="file-library-upload-buttons">
            <button type="button" onClick={() => input.current?.click()} disabled={uploading}>Choose files</button>
            <button type="button" onClick={() => folderInput.current?.click()} disabled={uploading || loading}>Add a folder</button>
          </div>
          <input ref={input} type="file" hidden multiple accept={[...TYPES, ".zip"].join(",")} onChange={upload} />
          <input ref={folderInput} type="file" hidden multiple {...{ webkitdirectory: "" }} onChange={addFolder} />
          <small>Up to {maxFiles} files, {maxFileMb} MB each (code ZIPs {maxZipMb} MB). Files go to <strong>{activeCollectionItem?.name || "Unfiled"}</strong>; a folder added from All files or Unfiled gets its own collection.</small>
          {uploading && <><span className="file-library-progress" role="status">{progress}</span><button type="button" onClick={() => { stop.current = true; }}>Stop</button></>}
        </div>
      </div>

      <div className="file-library-panel">
        <div className="file-library-panel-title">
          <div><h3>Use in answers</h3><p>Turn the Brain off without deleting anything. You can also switch off single files or collections.</p></div>
          <label className="file-library-master"><input type="checkbox" checked={prefs.use_library_files} onChange={(event) => setPrefs((current) => ({ ...current, use_library_files: event.target.checked }))} /> Let Eshu use the Brain</label>
        </div>
        <button type="button" onClick={saveGlobalPreference} disabled={saving}>{saving ? "Saving…" : "Save"}</button>
      </div>

      <div className="file-library-browser">
        <aside className="file-library-collections">
          <div className="file-library-collections-heading">
            <div><h3>Collections</h3><p>Group by subject, such as Coding or Marketing.</p></div>
          </div>
          <button type="button" className={`file-library-collection-nav ${activeCollection === "all" ? "active" : ""}`} onClick={() => setActiveCollection("all")}>
            <span><b>All files</b><small>Everything in the Brain</small></span><strong>{files.length}</strong>
          </button>
          <button type="button" className={`file-library-collection-nav ${activeCollection === "unfiled" ? "active" : ""}`} onClick={() => setActiveCollection("unfiled")}>
            <span><b>Unfiled</b><small>Not in a collection</small></span><strong>{unfiledCount}</strong>
          </button>
          {collections.map((collection) => <div className={`file-library-collection-wrap ${activeCollection === collection.id ? "active" : ""}`} key={collection.id}>
            <button type="button" className="file-library-collection-nav" onClick={() => setActiveCollection(collection.id)}>
              <span><b>{collection.name}</b><small>{collection.knowledge_enabled ? "Available to AI" : "Excluded from AI"}</small></span>
              <strong>{collection.file_count}</strong>
            </button>
          </div>)}
          <div className="file-library-create-collection">
            <label htmlFor="new-library-collection">New collection</label>
            <input id="new-library-collection" value={newCollectionName} onChange={(event) => setNewCollectionName(event.target.value)} maxLength={60} placeholder="e.g. Marketing" onKeyDown={(event) => { if (event.key === "Enter") createCollection(); }} />
            <button type="button" onClick={createCollection} disabled={creating || !newCollectionName.trim()}>{creating ? "Creating…" : "Create collection"}</button>
          </div>
        </aside>

        <div className="file-library-panel file-library-browser-content">
          <div className="file-library-panel-title">
            <div>
              <h3>{activeTitle} <span className="file-library-count">{visible.length}</span></h3>
              <p>{activeCollectionItem ? "Files in this collection. You can include or exclude the entire collection from AI retrieval." : activeCollection === "unfiled" ? "Files that have not been organized yet." : "Browse, search, and organize your uploaded reference files."}</p>
            </div>
            <input className="file-library-filter" type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Filter files…" aria-label="Filter uploaded files" />
          </div>

          {activeCollectionItem && <div className="file-library-collection-settings">
            <label><input type="checkbox" checked={activeCollectionItem.knowledge_enabled} onChange={() => toggleCollection(activeCollectionItem)} /> Use this collection in AI retrieval</label>
            <div>
              <button type="button" onClick={renameCollection}>Rename</button>
              <button type="button" className="file-library-delete" onClick={deleteCollection}>Delete collection</button>
            </div>
          </div>}

          {loading ? <p className="file-library-empty">Loading your files…</p> : visible.length === 0 ?
            <p className="file-library-empty">{filter ? "No files match that filter." : activeCollection === "all" ? "The Brain is empty. Add a PDF, e-book or document to get started." : "This collection is empty. Upload files here or move existing files into it."}</p> :
            <div className="file-library-list">
              {visible.map((file) => <article key={file.id} className={!file.knowledge_enabled || (file.collection_id !== null && !collections.find((item) => item.id === file.collection_id)?.knowledge_enabled) ? "is-excluded" : ""}>
                <div className="file-library-file-icon">{file.extension.replace(".", "").toUpperCase().slice(0, 4)}</div>
                <div className="file-library-file-info">
                  <strong title={file.name}>{file.name}</strong>
                  <small>{bytes(file.size_bytes)} · {file.word_count.toLocaleString()} words · {file.characters.toLocaleString()} characters{file.page_count ? ` · ${file.page_count} pages/sections` : ""}</small>
                  {file.collection_name && <small className="file-library-location">In {file.collection_name}</small>}
                  {file.extraction_note && <small className="file-library-note">{file.extraction_note}</small>}
                  <small>Added {file.created_at ? new Date(file.created_at.replace(" ", "T") + (file.created_at.endsWith("Z") ? "" : "Z")).toLocaleDateString() : "recently"}</small>
                </div>
                <div className="file-library-actions">
                  <label><input type="checkbox" checked={file.knowledge_enabled} onChange={() => toggleFile(file)} /> Use in AI</label>
                  <select aria-label={`Move ${file.name} to collection`} value={file.collection_id === null ? "unfiled" : String(file.collection_id)} onChange={(event) => moveFile(file, event.target.value)}>
                    <option value="unfiled">Unfiled</option>
                    {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
                  </select>
                  <button type="button" onClick={() => showPreview(file)} disabled={previewing === file.id}>{previewing === file.id ? "Loading…" : "Preview text"}</button>
                  <button type="button" className="file-library-delete" onClick={() => deleteFile(file)}>Delete</button>
                </div>
              </article>)}
            </div>}
        </div>
      </div>

      {preview && <div className="file-library-panel file-library-preview">
        <div className="file-library-panel-title"><div><h3>Extracted text · {preview.name}</h3><p>{preview.characters.toLocaleString()} characters stored for retrieval{preview.truncated ? `; preview limited to ${preview.text.length.toLocaleString()} characters` : ""}.</p></div>
          <button type="button" onClick={() => setPreview(null)}>Close preview</button>
        </div>
        <pre>{preview.text}</pre>
      </div>}

      <div className="file-library-privacy">
        <strong>Privacy and storage</strong>
        <p>Collections are private to your account. Deleting a collection moves its files to Unfiled; it never deletes document content. Disabling a collection excludes all its files from AI retrieval without changing their individual settings. Files are not shared with Discord automatically. Journals remain excluded from library retrieval.</p>
      </div>
      <p className="file-library-status" role="status">{status}</p>
    </section>
  );
}
