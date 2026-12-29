import { FormEvent, useEffect, useState } from "react";
import type { Project } from "./Extras";
import { request } from "./knowledgeApi";

type Doc = { id: number; name: string; knowledge_enabled: number; characters: number };
type Folder = { folder: string; files: number; scanning: boolean; missing: boolean };

export default function Projects({ projects, models, reload, isAdmin }: {
  projects: Project[]; models: string[]; reload: () => void; isAdmin: boolean;
}) {
  const active = projects.filter((p) => !p.archived);
  const [id, setId] = useState<number>();
  const project = active.find((p) => p.id === id) ?? active[0];
  const [form, setForm] = useState({ prompt: "", model: "", include: true });
  const [docs, setDocs] = useState<Doc[]>([]);
  const [folder, setFolder] = useState<Folder>();
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const desktop = (window as any).pywebview?.api;

  const loadDocs = async (pid: number) => setDocs(await request(`/documents?project_id=${pid}`));

  useEffect(() => {
    setDocs([]); setFolder(undefined); setPath(""); setStatus("");
    if (!project) return;
    setForm({ prompt: project.system_prompt || "", model: project.default_model || "", include: project.knowledge_enabled !== 0 });
    loadDocs(project.id).catch((e) => setStatus(e.message));
    if (isAdmin) request(`/projects/${project.id}/folder`).then((f: Folder) => { setFolder(f); setPath(f.folder); }, (e) => setStatus(e.message));
  }, [project?.id]);

  // Keep the file count current while a folder is still being read
  useEffect(() => {
    if (!project || !folder?.scanning) return;
    const timer = setTimeout(() => request(`/projects/${project.id}/folder`).then(setFolder, () => {}), 2000);
    return () => clearTimeout(timer);
  }, [folder, project?.id]);

  const attempt = async (work: () => Promise<string>) => {
    setBusy(true); setStatus("");
    try { setStatus(await work()); }
    catch (e) { setStatus((e as Error).message); }
    finally { setBusy(false); }
  };

  const create = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget, name = new FormData(element).get("name");
    attempt(async () => {
      const added = await request("/projects", { name });
      element.reset(); reload(); setId(added.id);
      return "Project created.";
    });
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    attempt(async () => {
      await request(`/projects/${project.id}/settings`, { system_prompt: form.prompt, default_model: form.model });
      await request(`/knowledge/projects/${project.id}`, { enabled: form.include });
      reload(); return "Saved.";
    });
  };
  const link = (next: string) => attempt(async () => {
    const result: Folder = await request(`/projects/${project.id}/folder`, { path: next });
    setFolder(result); setPath(result.folder); reload();
    return result.folder ? "Folder linked." : "Folder unlinked. The files on your computer are unchanged.";
  });
  const upload = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget, data = new FormData(element);
    data.set("project_id", String(project.id));
    attempt(async () => {
      const added = await request("/documents", data);
      element.reset(); await loadDocs(project.id);
      return added.files ? `Added ${added.files} files.` : "File added.";
    });
  };

  return (
    <section className="knowledge-page">
      <div className="knowledge-heading"><div><h2>Projects</h2><p>Give a piece of work its own instructions and files. Pick the project under a chat to use them.</p></div></div>
      <p className="knowledge-status" role="status">{status}</p>

      <div className="knowledge-panel">
        <form className="knowledge-create-project" onSubmit={create}>
          <input name="name" placeholder="New project name" aria-label="New project name" required maxLength={100} />
          <button disabled={busy}>Create project</button>
        </form>
        {project && <label className="knowledge-project-picker">Project
          <select value={project.id} onChange={(e) => setId(Number(e.target.value))}>
            {active.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>}
        {!project && <p className="knowledge-empty">No projects yet.</p>}
      </div>

      {project && <>
        <form className="knowledge-panel" onSubmit={save}>
          <h3>Instructions</h3>
          <textarea rows={4} value={form.prompt} maxLength={8000} onChange={(e) => setForm({ ...form, prompt: e.target.value })} placeholder="What should Eshu know or do in this project?" aria-label="Project instructions" />
          <label className="knowledge-project-picker">Model
            <select value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })}>
              <option value="">Auto (best fit)</option>
              {models.map((m) => <option key={m}>{m}</option>)}
            </select>
          </label>
          <label className="knowledge-inline-toggle"><input type="checkbox" checked={form.include} onChange={(e) => setForm({ ...form, include: e.target.checked })} /> Let answers use this project's files</label>
          <div><button disabled={busy}>Save</button></div>
        </form>

        {isAdmin && <div className="knowledge-panel">
          <h3>Folder on this computer</h3>
          <p>Eshu reads the files where they are, so changes show up without uploading. Code Copilot can work in this folder too.</p>
          <form className="knowledge-search" onSubmit={(e) => { e.preventDefault(); link(path); }}>
            <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="C:\Users\you\Projects\my-app" aria-label="Folder path" />
            {desktop?.pick_folder && <button type="button" disabled={busy} onClick={() => desktop.pick_folder().then((p: string | null) => p && link(p))}>Browse</button>}
            <button disabled={busy || !path.trim() || path === folder?.folder}>Link folder</button>
          </form>
          {folder?.folder && <div className="knowledge-memory-fields">
            <small>{folder.missing ? "This folder can't be found right now." : `${folder.files.toLocaleString()} files readable${folder.scanning ? ", still reading…" : "."}`}</small>
            <button type="button" disabled={busy} onClick={() => link("")}>Unlink</button>
          </div>}
          <small>Reads text, code, PDF and Word files, up to 2,000. Passwords and key files, and folders such as node_modules, are skipped. Scanned PDFs are not read here; add those in Brain.</small>
        </div>}

        <div className="knowledge-panel">
          <h3>Uploaded files ({docs.length})</h3>
          {docs.length > 0 && <div className="knowledge-documents">{docs.map((doc) => <article key={doc.id}>
            <div className="knowledge-doc-name"><strong>{doc.name}</strong><small>{doc.characters.toLocaleString()} characters</small></div>
            <label className="knowledge-inline-toggle"><input type="checkbox" checked={!!doc.knowledge_enabled} onChange={() => attempt(async () => {
              await request(`/knowledge/documents/${doc.id}`, { enabled: !doc.knowledge_enabled }); await loadDocs(project.id); return "";
            })} /> Include</label>
            <button type="button" className="danger-outline" onClick={() => confirm("Delete this file from the project?") && attempt(async () => {
              await request(`/documents/${doc.id}/delete`, {}); await loadDocs(project.id); return "Deleted.";
            })}>Delete</button>
          </article>)}</div>}
          <form className="knowledge-upload" onSubmit={upload}>
            <input type="file" name="file" accept=".zip,.pdf,.docx,.epub,.html,.htm,.txt,.md,.csv,.json,.xml,.yml,.yaml,.log,.py,.ts,.tsx,.js,.jsx,.toml,.css,.sql,.go,.rs,.java,.sh" aria-label="File to upload" required />
            <button disabled={busy}>Upload</button>
          </form>
          <small>Documents up to 100 MB; code ZIPs up to 250 MB.</small>
        </div>
      </>}
    </section>
  );
}
