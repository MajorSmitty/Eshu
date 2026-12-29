import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";

type DiscoveredSkill = {
  name: string;
  description: string;
  path: string;
  license: string;
  license_file: string;
  license_excerpt: string;
  compatibility: string;
  preview: string;
  reference_files: string[];
  scripts_present: boolean;
  assets_present: boolean;
  warnings: string[];
  line_count: number;
};

type ScanResult = {
  repo_url: string;
  owner: string;
  repo: string;
  ref: string;
  commit_sha: string;
  skills: DiscoveredSkill[];
};

type InstalledSkill = {
  id: number;
  name: string;
  description: string;
  repo_url: string;
  ref: string;
  skill_path: string;
  commit_sha: string;
  enabled: boolean;
  license: string;
  license_file: string;
  compatibility: string;
  scripts_present: boolean;
  last_checked_at?: string | null;
  reference_count: number;
  reference_files: string[];
  allow_browser: boolean;
  allow_discord: boolean;
  allow_incognito: boolean;
  source: "github" | "file" | "written";
};

type UpdatePreview = {
  has_update: boolean;
  current_commit: string;
  latest_commit: string;
  new_description?: string;
  new_license?: string;
  new_license_file?: string;
  new_license_excerpt?: string;
  new_warnings?: string[];
  new_preview?: string;
  instructions_changed?: boolean;
  reference_files?: string[];
  scripts_present?: boolean;
};

type InstalledPreview = {
  id: number;
  name: string;
  description: string;
  license: string;
  license_file: string;
  license_excerpt: string;
  compatibility: string;
  instructions: string;
  references: { path: string; content: string }[];
  scripts_present: boolean;
  commit_sha: string;
  repo_url: string;
  skill_path: string;
};

async function api<T = any>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, body === undefined ? { credentials: "same-origin" } : {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail || `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

type Draft = { id: number | null; name: string; description: string; instructions: string };
const emptyDraft: Draft = { id: null, name: "", description: "", instructions: "" };

function shortSha(value: string) {
  return value ? `${value.slice(0, 8)}…${value.slice(-6)}` : "Unknown";
}

export default function SkillsManager() {
  const [installed, setInstalled] = useState<InstalledSkill[]>([]);
  const [repoUrl, setRepoUrl] = useState("");
  const [ref, setRef] = useState("main");
  const [subpath, setSubpath] = useState("");
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [trustConfirmed, setTrustConfirmed] = useState(false);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<InstalledPreview | null>(null);
  const [updates, setUpdates] = useState<Record<number, UpdatePreview>>({});
  const [adding, setAdding] = useState<"" | "write" | "file" | "github">("");
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [upload, setUpload] = useState<{ file: File; skills: DiscoveredSkill[] } | null>(null);

  const refresh = async () => {
    const data = await api<InstalledSkill[]>("/skills");
    setInstalled(data);
  };

  useEffect(() => {
    refresh().catch((reason) => setError(reason instanceof Error ? reason.message : "Could not load installed skills"));
  }, []);

  const filteredInstalled = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return installed;
    return installed.filter((skill) => `${skill.name} ${skill.description} ${skill.repo_url}`.toLowerCase().includes(term));
  }, [installed, query]);

  const discover = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setStatus("Scanning the public GitHub repository…");
    setScan(null);
    setSelected([]);
    setTrustConfirmed(false);
    try {
      const result = await api<ScanResult>("/skills/discover", { repo_url: repoUrl, ref, subpath });
      setScan(result);
      setStatus(`Found ${result.skills.length} valid skill${result.skills.length === 1 ? "" : "s"} at commit ${shortSha(result.commit_sha)}.`);
      if (result.skills.length === 1) setSelected([result.skills[0].path]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Repository scan failed");
      setStatus("");
    } finally {
      setBusy(false);
    }
  };

  const toggleCandidate = (path: string) => {
    setSelected((old) => old.includes(path) ? old.filter((item) => item !== path) : [...old, path]);
  };

  const installSelected = async () => {
    if (!scan || !selected.length || !trustConfirmed) return;
    setBusy(true);
    setError("");
    let installedCount = 0;
    const failures: string[] = [];
    for (const skillPath of selected) {
      const skill = scan.skills.find((candidate) => candidate.path === skillPath);
      try {
        await api("/skills/install", {
          repo_url: scan.repo_url,
          ref: scan.ref,
          commit_sha: scan.commit_sha,
          skill_path: skillPath,
          confirm_trust: true,
        });
        installedCount += 1;
      } catch (reason) {
        failures.push(`${skill?.name || skillPath || "Root skill"}: ${reason instanceof Error ? reason.message : "Import failed"}`);
      }
    }
    await refresh().catch((reason) => failures.push(reason instanceof Error ? reason.message : "Could not refresh skills"));
    setBusy(false);
    setScan(null);
    setSelected([]);
    setTrustConfirmed(false);
    setStatus(installedCount ? `Installed ${installedCount} skill${installedCount === 1 ? "" : "s"}. Scripts were not imported or executed.` : "No skills were installed.");
    setError(failures.join("\n"));
  };

  const updateSettings = async (skill: InstalledSkill, patch: Partial<InstalledSkill>) => {
    const next = { ...skill, ...patch };
    setInstalled((rows) => rows.map((row) => row.id === skill.id ? next : row));
    try {
      await api(`/skills/${skill.id}/settings`, {
        enabled: next.enabled,
        allow_browser: next.allow_browser,
        allow_discord: next.allow_discord,
        allow_incognito: next.allow_incognito,
      });
      setStatus(`${skill.name} settings saved.`);
      setError("");
    } catch (reason) {
      setInstalled((rows) => rows.map((row) => row.id === skill.id ? skill : row));
      setError(reason instanceof Error ? reason.message : "Could not save skill settings");
    }
  };

  const openPreview = async (skill: InstalledSkill) => {
    setError("");
    try {
      setPreview(await api<InstalledPreview>(`/skills/${skill.id}/preview`));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load skill preview");
    }
  };

  const checkUpdate = async (skill: InstalledSkill) => {
    setBusy(true);
    setError("");
    setStatus(`Checking ${skill.name} for updates…`);
    try {
      const result = await api<UpdatePreview>(`/skills/${skill.id}/check-update`, {});
      setUpdates((old) => ({ ...old, [skill.id]: result }));
      setStatus(result.has_update ? `${skill.name} has an update available. Review the preview before applying it.` : `${skill.name} is up to date.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not check for updates");
      setStatus("");
    } finally {
      setBusy(false);
    }
  };

  const applyUpdate = async (skill: InstalledSkill, update: UpdatePreview) => {
    const approved = window.confirm(`Update ${skill.name} from ${shortSha(update.current_commit)} to ${shortSha(update.latest_commit)}? Review the new instructions and license preview first. This replaces its current skill instructions.`);
    if (!approved) return;
    setBusy(true);
    setError("");
    try {
      await api(`/skills/${skill.id}/update`, { confirm_trust: true, expected_commit_sha: update.latest_commit });
      setUpdates((old) => { const next = { ...old }; delete next[skill.id]; return next; });
      await refresh();
      setStatus(`${skill.name} updated successfully.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not update skill");
    } finally {
      setBusy(false);
    }
  };

  const show = (tab: "write" | "file" | "github") => {
    setAdding(adding === tab ? "" : tab); setDraft(emptyDraft); setUpload(null); setStatus(""); setError("");
  };

  const saveDraft = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      const saved = await api<{ name: string }>("/skills/write", draft);
      await refresh(); setAdding(""); setDraft(emptyDraft); setStatus(`${saved.name} saved.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save the skill");
    } finally {
      setBusy(false);
    }
  };

  const editSkill = async (skill: InstalledSkill) => {
    setError("");
    try {
      const full = await api<InstalledPreview>(`/skills/${skill.id}/preview`);
      setDraft({ id: skill.id, name: full.name, description: full.description, instructions: full.instructions });
      setAdding("write");
      document.querySelector(".skills-manager")?.scrollIntoView();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not open the skill");
    }
  };

  const sendFile = async (file: File, confirm: boolean) => {
    setBusy(true); setError(""); setStatus("");
    const form = new FormData();
    form.append("file", file);
    form.append("confirm_trust", String(confirm));
    try {
      const response = await fetch("/api/skills/import-file", { method: "POST", credentials: "same-origin", body: form });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(data?.detail || `Request failed (${response.status})`);
      if (!confirm) { setUpload({ file, skills: data.skills }); return; }
      await refresh(); setUpload(null); setAdding("");
      setStatus(data.installed.length ? `Added ${data.installed.join(", ")}.` : "Nothing was added.");
      setError((data.skipped || []).join("\n"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not read that file");
    } finally {
      setBusy(false);
    }
  };

  const removeSkill = async (skill: InstalledSkill) => {
    if (!window.confirm(`Remove ${skill.name} from Eshu? This only removes the imported skill from your account.`)) return;
    setBusy(true);
    setError("");
    try {
      await api(`/skills/${skill.id}/delete`, {});
      setInstalled((rows) => rows.filter((row) => row.id !== skill.id));
      setStatus(`${skill.name} removed.`);
      if (preview?.id === skill.id) setPreview(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not remove skill");
    } finally {
      setBusy(false);
    }
  };


  return (
    <div className="skills-manager">
      <div className="skills-intro">
        <div>
          <h3>Skills</h3>
          <p>A skill is a set of instructions for one kind of job. Eshu uses it when you name it or your request clearly matches what it is for, and says so under the reply.</p>
        </div>
      </div>

      <div className="skills-add">
        <button type="button" className={adding === "write" ? "on" : ""} onClick={() => show("write")}>✎ Write a skill</button>
        <button type="button" className={adding === "file" ? "on" : ""} onClick={() => show("file")}>⇪ Import a file</button>
        <button type="button" className={adding === "github" ? "on" : ""} onClick={() => show("github")}>Import from GitHub</button>
      </div>

      {status && <p className="skills-status" role="status">{status}</p>}
      {error && <pre className="skills-error" role="alert">{error}</pre>}

      {adding === "write" && <section className="skills-panel card">
        <h3>{draft.id === null ? "Write a skill" : "Edit skill"}</h3>
        <form className="skills-import-form" onSubmit={saveDraft}>
          <label>Name<input required maxLength={80} value={draft.name} placeholder="weekly-report" onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          <label>When should Eshu use it?<input required maxLength={1024} value={draft.description} placeholder="Use when writing my weekly status report for work" onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
          <label>Instructions<textarea required rows={9} value={draft.instructions} placeholder={"Keep it under one page.\nStart with what was finished, then what is blocked."} onChange={(e) => setDraft({ ...draft, instructions: e.target.value })} /></label>
          {draft.instructions.length > 9000 && <p className="skills-warning-text">Only the first 9,000 characters are given to the model.</p>}
          <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save skill"}</button>
        </form>
      </section>}

      {adding === "file" && <section className="skills-panel card">
        <h3>Import a file</h3>
        <p className="muted">Choose a SKILL.md, or a .zip of a skill folder. Only the instructions and text references are read. Scripts are never run.</p>
        <input type="file" accept=".md,.zip" aria-label="Skill file" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; setUpload(null); if (file) void sendFile(file, false); }} />
        {upload && <>
          {upload.skills.map((skill) => <article className="skills-candidate" key={skill.path || skill.name}>
            <strong>{skill.name}</strong><p>{skill.description}</p>
            {skill.warnings.length > 0 && <ul className="skills-warnings">{skill.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
            <details className="skills-detail"><summary>Read the instructions</summary><pre>{skill.preview}</pre></details>
          </article>)}
          <p className="muted">Only add instructions you have read and trust.</p>
          <button type="button" disabled={busy} onClick={() => void sendFile(upload.file, true)}>{`Add ${upload.skills.length} skill${upload.skills.length === 1 ? "" : "s"}`}</button>
        </>}
      </section>}

      {adding === "github" && <section className="skills-panel card">
        <div className="skills-panel-heading">
          <div><h3>Import from GitHub</h3><p>Public repositories only. Scripts are never run.</p></div>
          <a href="https://agentskills.io/specification" target="_blank" rel="noopener noreferrer">Agent Skills format ↗</a>
        </div>
        <form className="skills-import-form" onSubmit={discover}>
          <label>GitHub repository URL<input type="url" required value={repoUrl} onChange={(event) => setRepoUrl(event.target.value)} placeholder="https://github.com/owner/repository" /></label>
          <div className="skills-form-grid">
            <label>Branch, tag, or ref<input value={ref} onChange={(event) => setRef(event.target.value)} placeholder="main" /></label>
            <label>Skill folder path (optional)<input value={subpath} onChange={(event) => setSubpath(event.target.value)} placeholder="skills/pdf-processing" /></label>
          </div>
          <button type="submit" disabled={busy || !repoUrl.trim()}>{busy ? "Scanning…" : "Find skills"}</button>
        </form>

        {scan && <div className="skills-discovery">
          <div className="skills-discovery-heading">
            <div><strong>Discovered skills</strong><p><a href={scan.repo_url} target="_blank" rel="noopener noreferrer">{scan.owner}/{scan.repo}</a> · {scan.ref} · commit {shortSha(scan.commit_sha)}</p></div>
            <div className="skills-selection-controls">
              <button type="button" onClick={() => setSelected(scan.skills.map((skill) => skill.path))} disabled={busy}>Select all</button>
              <button type="button" onClick={() => setSelected([])} disabled={busy}>Deselect all</button>
            </div>
          </div>
          {scan.skills.map((skill) => {
            const key = skill.path || "__root__";
            return <article className="skills-candidate" key={key}>
              <label className="skills-candidate-select"><input type="checkbox" checked={selected.includes(skill.path)} onChange={() => toggleCandidate(skill.path)} />
                <span><strong>{skill.name}</strong><small>{skill.description}</small></span>
              </label>
              <div className="skills-meta-line">
                <span>{skill.path || "Repository root"}</span>
                <span>License: {skill.license || skill.license_file || "Not declared"}</span>
                <span>{skill.reference_files.length} text references</span>
                {skill.scripts_present && <span className="skills-warning-text">Scripts detected · not executed</span>}
              </div>
              {skill.warnings.length > 0 && <ul className="skills-warnings">{skill.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
              <details className="skills-detail">
                <summary>Preview instructions and license</summary>
                <pre>{skill.preview}</pre>
                {skill.license_excerpt && <pre className="skills-license-preview">{skill.license_excerpt}</pre>}
              </details>
            </article>;
          })}
          <label className="skills-trust-check"><input type="checkbox" checked={trustConfirmed} onChange={(event) => setTrustConfirmed(event.target.checked)} /> I reviewed the selected skill instructions, source repository, and license information. I understand imported content is untrusted guidance.</label>
          <button type="button" onClick={installSelected} disabled={busy || !trustConfirmed || selected.length === 0}>{busy ? "Installing…" : `Install ${selected.length} selected`}</button>
        </div>}
      </section>}

      <section className="skills-panel card">
        <div className="skills-panel-heading">
          <div><h3>Your skills</h3><p>Untick a skill to switch it off.</p></div>
          <input className="skills-filter" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter skills…" aria-label="Filter installed skills" />
        </div>
        {filteredInstalled.length === 0 ? <p className="muted skills-empty">{installed.length ? "No installed skills match this search." : "No skills yet. Write one, or import one."}</p> :
          <div className="skills-installed-list">
            {filteredInstalled.map((skill) => {
              const update = updates[skill.id];
              return <article className={`skills-installed-card ${skill.enabled ? "is-enabled" : "is-disabled"}`} key={skill.id}>
                <div className="skills-installed-main">
                  <label className="skills-enable"><input type="checkbox" checked={skill.enabled} onChange={(event) => updateSettings(skill, { enabled: event.target.checked })} /><span><strong>{skill.name}</strong><small>{skill.description}</small></span></label>
                  {skill.source === "github"
                    ? <button type="button" onClick={() => openPreview(skill)} disabled={busy}>Preview</button>
                    : <button type="button" onClick={() => void editSkill(skill)} disabled={busy}>Edit</button>}
                </div>
                <details className="skills-detail">
                  <summary>Details</summary>
                  <div className="skills-meta-line">
                    {skill.source === "github" ? <>
                      <a href={skill.repo_url} target="_blank" rel="noopener noreferrer">{skill.repo_url}</a>
                      <span>{skill.ref} · {shortSha(skill.commit_sha)}</span>
                      <span>License: {skill.license || skill.license_file || "Not declared"}</span>
                    </> : <span>{skill.source === "file" ? "Imported from a file" : "Written by you"}</span>}
                    {skill.scripts_present && <span className="skills-warning-text">Has scripts (never run)</span>}
                  </div>
                  <div className="skills-permissions">
                    <strong>Use it in</strong>
                    <label><input type="checkbox" checked={skill.allow_browser} disabled={!skill.enabled || busy} onChange={(event) => updateSettings(skill, { allow_browser: event.target.checked })} /> Chats and Code Copilot</label>
                    <label><input type="checkbox" checked={skill.allow_discord} disabled={!skill.enabled || busy} onChange={(event) => updateSettings(skill, { allow_discord: event.target.checked })} /> My Discord DMs</label>
                    <label><input type="checkbox" checked={skill.allow_incognito} disabled={!skill.enabled || busy} onChange={(event) => updateSettings(skill, { allow_incognito: event.target.checked })} /> Incognito chats</label>
                  </div>
                </details>
                <div className="skills-actions">
                  {skill.source === "github" && <button type="button" onClick={() => checkUpdate(skill)} disabled={busy}>Check for updates</button>}
                  <button type="button" onClick={() => removeSkill(skill)} disabled={busy}>Remove</button>
                  {update?.has_update && <button type="button" onClick={() => applyUpdate(skill, update)} disabled={busy}>Review & update</button>}
                </div>
                {update && <div className="skills-update-preview">
                  {update.has_update ? <>
                    <strong>Update available</strong><p>{shortSha(update.current_commit)} → {shortSha(update.latest_commit)}</p>
                    {update.instructions_changed && <p>SKILL.md instructions have changed.</p>}
                    {update.new_description && <p>New description: {update.new_description}</p>}
                    <p>License: {update.new_license || update.new_license_file || "Not declared"}</p>
                    {update.new_warnings?.map((warning, index) => <p className="skills-warning-text" key={index}>{warning}</p>)}
                    <details><summary>Preview updated instructions</summary><pre>{update.new_preview}</pre>{update.new_license_excerpt && <pre>{update.new_license_excerpt}</pre>}</details>
                  </> : <span>Already up to date · {shortSha(update.current_commit)}</span>}
                </div>}
              </article>;
            })}
          </div>}
      </section>

      {preview && <div className="skills-modal-backdrop" role="presentation" onClick={() => setPreview(null)}>
        <section className="skills-modal card" role="dialog" aria-modal="true" aria-labelledby="skills-preview-title" onClick={(event) => event.stopPropagation()}>
          <div className="skills-panel-heading"><div><h3 id="skills-preview-title">{preview.name}</h3><p>{preview.description}</p></div><button type="button" onClick={() => setPreview(null)}>Close</button></div>
          <p className="muted">{preview.repo_url} · commit {shortSha(preview.commit_sha)} · {preview.license || preview.license_file || "No license declared"}</p>
          <pre>{preview.instructions}</pre>
          {preview.license_excerpt && <details><summary>License text</summary><pre>{preview.license_excerpt}</pre></details>}
          {preview.references.map((resource) => <details key={resource.path}><summary>{resource.path}</summary><pre>{resource.content}</pre></details>)}
          {preview.scripts_present && <p className="skills-warning-text">This package contains scripts. Eshu does not execute imported scripts.</p>}
        </section>
      </div>}

    </div>
  );
}
