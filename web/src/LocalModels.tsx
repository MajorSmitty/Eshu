import { FormEvent, useEffect, useRef, useState } from "react";
import { request } from "./knowledgeApi";

type Model = { name: string; gb: number; chat: boolean; search: boolean; vision: boolean; tools: boolean; fits: boolean };
type Offer = { name: string; gb: number; about: string; fits: boolean; installed: boolean };
type Overview = {
  running: boolean; ollama_installed: boolean; models: Model[]; selected: string; recommended: Offer[];
  hardware: { ram_gb: number; vram_gb: number; model_budget_gb: number };
  jobs: Record<string, string>; auto: Record<string, string | null>;
};

const JOBS = [["quick", "Everyday chat"], ["writing", "Writing and longer answers"], ["code", "Code and Think hard"]];

export default function LocalModels({ isAdmin, showAuto, selected, onSelect, onChange }: {
  isAdmin: boolean; showAuto?: boolean; selected: string; onSelect: (name: string) => void; onChange: () => void;
}) {
  const [data, setData] = useState<Overview>();
  const [status, setStatus] = useState("");
  const [download, setDownload] = useState<{ name: string; text: string; percent?: number }>();
  const [name, setName] = useState("");
  const stop = useRef<AbortController>();

  const load = () => request("/models/overview").then((next: Overview) => { setData(next); onChange(); }, (e) => setStatus(e.message));
  useEffect(() => { load(); return () => stop.current?.abort(); }, []);

  const attempt = async (work: () => Promise<unknown>, done = "") => {
    setStatus("");
    try { await work(); await load(); setStatus(done); }
    catch (e) { setStatus((e as Error).message); }
  };

  async function pull(model: string) {
    stop.current = new AbortController();
    setDownload({ name: model, text: "Starting…" }); setStatus("");
    try {
      const res = await fetch("/api/manage/models/pull", { method: "POST", credentials: "same-origin", signal: stop.current.signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: model }) });
      if (!res.ok || !res.body) throw new Error("The download could not start.");
      const reader = res.body.getReader(), decoder = new TextDecoder();
      let buffer = "", last = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines.filter(Boolean)) {
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          last = event.status;
          setDownload({ name: model, text: event.status, percent: event.total ? Math.round(100 * (event.completed ?? 0) / event.total) : undefined });
        }
      }
      if (last !== "success") throw new Error("The download stopped early. Start it again to resume.");
      setName("");
      setStatus(`${model} is ready.`);
    } catch (e) {
      setStatus((e as Error).name === "AbortError" ? "Download cancelled. Starting it again resumes where it left off." : (e as Error).message);
    } finally {
      setDownload(undefined);
      load();
    }
  }

  if (!data) return <section className="knowledge-page"><p role="status">{status || "Loading…"}</p></section>;
  const { hardware } = data;
  const chat = data.models.filter((m) => m.chat);
  const tags = (m: Model) => m.search ? ["Search only"] : ["Chat", ...(m.vision ? ["Images"] : []), ...(m.tools ? ["Tools"] : [])];
  const submit = (e: FormEvent) => { e.preventDefault(); if (name.trim()) pull(name.trim()); };

  return (
    <section className="knowledge-page">
      <div className="knowledge-heading"><div><h2>Local Models</h2>
        <p>This computer has {hardware.ram_gb} GB of memory{hardware.vram_gb ? ` and ${hardware.vram_gb} GB of graphics memory` : " and no graphics card was detected"}. Models up to about {hardware.model_budget_gb} GB should run well.</p>
      </div></div>
      {status && <p className="knowledge-status" role="status">{status}</p>}

      {!data.running && <div className="knowledge-panel">
        <h3>{data.ollama_installed ? "Ollama isn't running" : "Ollama isn't installed"}</h3>
        <p>Eshu runs models through Ollama, a free program. {data.ollama_installed ? "Open it, then check again." : "Install it, open it, then check again."}</p>
        <div className="discord-actions">
          {!data.ollama_installed && <a href="https://ollama.com/download" target="_blank" rel="noreferrer">Download Ollama</a>}
          <button onClick={() => attempt(async () => {})}>Check again</button>
        </div>
      </div>}

      {data.running && <div className="knowledge-panel">
        <h3>Installed</h3>
        <div className="knowledge-documents">
          {chat.length > 0 && <article className="model-row">
            <div className="knowledge-doc-name"><strong>Auto</strong><small>Eshu picks a model for each message.</small></div>
            <button disabled={!selected} onClick={() => onSelect("")}>{selected ? "Use" : "In use"}</button>
          </article>}
          {data.models.map((m) => <article key={m.name} className="model-row">
            <div className="knowledge-doc-name"><strong>{m.name}</strong>
              <small>{m.gb} GB · {tags(m).join(", ")}{m.chat && !m.fits && <span className="model-warn"> · Large for this computer, may be slow</span>}</small>
            </div>
            {m.chat && <button disabled={selected === m.name} onClick={() => onSelect(m.name)}>{selected === m.name ? "In use" : "Use"}</button>}
            {isAdmin && <button className="danger-outline" onClick={() => confirm(`Remove ${m.name} from Ollama?`)
              && attempt(() => request("/manage/models/delete", { name: m.name }), "Removed.")}>Remove</button>}
          </article>)}
          {!data.models.length && <p className="knowledge-empty">No models yet. {isAdmin ? "Install one below." : "Ask an admin to install one."}</p>}
        </div>
      </div>}

      {data.running && isAdmin && <div className="knowledge-panel">
        <h3>Get models</h3>
        {download && <div className="model-download" role="status">
          <span>Downloading {download.name}: {download.percent === undefined ? download.text : `${download.percent}%`}</span>
          <progress max={100} value={download.percent} />
          <button onClick={() => stop.current?.abort()}>Cancel</button>
        </div>}
        <div className="knowledge-documents">
          {data.recommended.filter((o) => !o.installed).map((o) => <article key={o.name} className="model-row">
            <div className="knowledge-doc-name"><strong>{o.name}</strong>
              <small>About {o.gb} GB · {o.about}{!o.fits && <span className="model-warn"> · Too large to run well here</span>}</small>
            </div>
            <button disabled={!!download} onClick={() => (o.fits || confirm(`${o.name} may be very slow on this computer. Download it anyway?`)) && pull(o.name)}>Install</button>
          </article>)}
        </div>
        <form className="knowledge-search" onSubmit={submit}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Any other model name from ollama.com" aria-label="Model name" />
          <button disabled={!!download || !name.trim()}>Download</button>
        </form>
      </div>}

      {data.running && isAdmin && chat.length > 0 && <details className="knowledge-panel" open={showAuto} ref={(el) => { if (el && showAuto) el.scrollIntoView({ block: "nearest" }); }}>
        <summary>What Auto uses</summary>
        <p>Applies to everyone on this computer, including Discord.</p>
        {JOBS.map(([job, label]) => <label key={job} className="knowledge-project-picker">{label}
          <select value={chat.some((m) => m.name === data.jobs[job]) ? data.jobs[job] : ""}
            onChange={(e) => attempt(() => request("/models/jobs", { job, name: e.target.value }), "Saved.")}>
            <option value="">Automatic{data.auto[job] ? ` (${data.auto[job]})` : ""}</option>
            {chat.map((m) => <option key={m.name}>{m.name}</option>)}
          </select>
        </label>)}
      </details>}
    </section>
  );
}
