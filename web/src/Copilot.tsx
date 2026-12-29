import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown";

type Change = { name: string; new_file: boolean; diff: string };
type Info = {
  folder: string; suggested: string | null; models: { name: string; gb: number }[];
  ram_gb: number; vram_gb: number; context: number;
};
type Entry = { you?: string; answer?: string; step?: string; checks?: string };

async function call(path: string, body?: object) {
  const res = await fetch("/api/copilot" + path, {
    credentials: "same-origin",
    ...(body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request failed.");
  return data;
}

type Linked = { id: number; name: string; folder?: string; archived?: number };

export default function Copilot({ hidden, projects, projectId }: { hidden: boolean; projects: Linked[]; projectId?: number }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [folder, setFolder] = useState("");
  const [saved, setSaved] = useState("");
  const [model, setModel] = useState("");
  const [log, setLog] = useState<Entry[]>([]);
  const [files, setFiles] = useState<Change[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [applied, setApplied] = useState(false);
  const session = useRef<string>();
  const stop = useRef<AbortController>();
  const desktop = (window as any).pywebview?.api;
  const linked = projects.filter((p) => p.folder && !p.archived);
  const [chosen, setChosen] = useState<number>();
  const project = linked.find((p) => p.id === chosen);
  const ready = project ? project.folder! : saved;

  // Follow the project picked elsewhere in Code Copilot, if it has a folder
  useEffect(() => { setChosen(linked.some((p) => p.id === projectId) ? projectId : undefined); }, [projectId]);
  // A different folder needs a new session: changes proposed for the old one no longer apply
  useEffect(() => { session.current = undefined; setLog([]); setFiles([]); setApplied(false); setNotice(""); }, [project?.id, project?.folder]);

  useEffect(() => {
    call("").then((data: Info & { folder: string }) => {
      setInfo(data); setFolder(data.folder); setSaved(data.folder);
    }, (e) => setNotice(e.message));
    return () => stop.current?.abort();
  }, []);

  const attempt = (work: () => Promise<void>) => { setNotice(""); work().catch((e) => setNotice(e.message)); };

  const useFolder = (path: string) => attempt(async () => {
    const data = await call("/folder", { path });
    setFolder(data.folder); setSaved(data.folder);
    session.current = undefined; setLog([]); setFiles([]); setApplied(false);
  });

  async function send() {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true); setNotice(""); setApplied(false); setText("");
    setLog((old) => [...old, { you: message }]);
    stop.current = new AbortController();
    try {
      const res = await fetch("/api/copilot/run", {
        method: "POST", credentials: "same-origin", signal: stop.current.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, session: session.current ?? null, model: model || null, project_id: project?.id ?? null }),
      });
      if (!res.ok || !res.body) {
        const data = await res.json().catch(() => null);
        if (res.status === 404) session.current = undefined;
        throw new Error(typeof data?.detail === "string" ? data.detail : "The request failed.");
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines.filter(Boolean)) {
          const event = JSON.parse(line);
          if (event.session) session.current = event.session;
          if (event.files) setFiles(event.files);
          if (event.error) setNotice(event.error);
          if (event.status) setLog((old) => [...old, { step: event.status }]);
          if (event.checks) setLog((old) => [...old, { checks: event.checks }]);
          if (event.answer) setLog((old) => [...old, { answer: event.answer }]);
        }
      }
    } catch (e) {
      const stopped = (e as Error).name === "AbortError";
      setNotice(stopped ? "Stopped. Send another message to continue." : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const finish = (action: "apply" | "discard" | "undo") => attempt(async () => {
    const data = await call("/" + action, { session: session.current });
    setApplied(action === "apply");
    if (action !== "undo") setFiles([]);
    setNotice(action === "apply" ? `Saved ${data.applied.length} file(s).` : action === "undo" ? "Changes undone." : "Changes discarded.");
  });

  return (
    <div className="list copilot" hidden={hidden}>
      <div className="card">
        <h3>Project folder</h3>
        {linked.length > 0 && <select value={chosen ?? ""} disabled={busy} onChange={(e) => setChosen(Number(e.target.value) || undefined)} aria-label="Work in">
          <option value="">A folder I choose here</option>
          {linked.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>}
        {project ? <small>{project.folder}<br />This folder is linked to the project. Change it on the Projects page.</small> : <div className="row">
          <input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="C:\Users\you\Projects\my-app" aria-label="Project folder" />
          {desktop?.pick_folder && <button disabled={busy} onClick={() => desktop.pick_folder().then((p: string | null) => p && useFolder(p))}>Browse</button>}
          <button disabled={busy || !folder.trim()} onClick={() => useFolder(folder)}>Use folder</button>
        </div>}
        <select value={model} onChange={(e) => setModel(e.target.value)} disabled={busy} aria-label="Coding model">
          <option value="">Auto{info?.suggested ? ` (${info.suggested})` : ""}</option>
          {info?.models.map((m) => <option key={m.name} value={m.name}>{m.name} · {m.gb} GB</option>)}
        </select>
        {info && <small>This computer: {info.ram_gb} GB memory, {info.vram_gb ? `${info.vram_gb} GB graphics memory` : "no graphics card detected"}. Context limit: {info.context.toLocaleString()} tokens.</small>}
        {info && !info.models.length && <p>No model that can use tools was found. Open Ollama and install one, such as qwen3.5:4b.</p>}
      </div>

      {log.map((entry, i) =>
        entry.you ? <div key={i} className="card mine">{entry.you}</div>
        : entry.answer ? <div key={i} className="card"><Markdown text={entry.answer} /></div>
        : entry.checks ? <details key={i}><summary>Check results</summary><pre>{entry.checks}</pre></details>
        : <small key={i}>{entry.step}</small>)}

      {files.length > 0 && <div className="card">
        <h3>Proposed changes</h3>
        {files.map((f) => <details key={f.name} open>
          <summary>{f.name}{f.new_file ? " (new file)" : ""}</summary>
          <pre className="diff">{f.diff}</pre>
        </details>)}
        <div className="row">
          <button className="send" disabled={busy} onClick={() => finish("apply")}>Apply changes</button>
          <button disabled={busy} onClick={() => finish("discard")}>Discard</button>
        </div>
      </div>}

      {applied && <button onClick={() => finish("undo")}>Undo the last apply</button>}
      {notice && <p role="status">{notice}</p>}
      <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} disabled={!ready}
        placeholder={ready ? "Describe the change or ask about the code" : "Choose a folder first"} aria-label="Message" />
      <div className="row">
        <button className="send" disabled={busy || !ready || !text.trim()} onClick={send}>{busy ? "Working…" : "Send"}</button>
        {busy && <button onClick={() => stop.current?.abort()}>Stop</button>}
      </div>
    </div>
  );
}
