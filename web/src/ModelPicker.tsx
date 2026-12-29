import { useEffect, useState } from "react";
import { request } from "./knowledgeApi";

type Model = { name: string; gb: number; vision: boolean; tools: boolean; fits: boolean; about: string; loaded: boolean; auto_for: string[] };
const JOBS: Record<string, string> = { quick: "everyday chat", writing: "writing", code: "code" };

export default function ModelPicker({ value, onPick, override, onConfigure }: {
  value: string; onPick: (name: string) => void; override?: { project: string; model: string }; onConfigure?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState<Model[] | null>(null);

  // Asked each time it opens, so new models and the loaded one are current.
  useEffect(() => {
    if (open) request("/models/picker").then((d) => setModels(d.models), () => setModels([]));
  }, [open]);

  const choose = (name: string) => { onPick(name); setOpen(false); };
  const facts = (m: Model) => [`${m.gb} GB`, m.vision ? "images" : "", m.tools ? "tools" : "no tools", m.fits ? "" : "too big for this PC, slow"].filter(Boolean).join(" · ");

  return <div className="model-picker" onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
    <button type="button" data-keep className="model-current" aria-expanded={open} aria-label="Choose model" onClick={() => setOpen(!open)}>
      <span><b>{value || "Auto (best fit)"}</b>
        <small>{override ? `${override.project} uses ${override.model}` : value ? "Used for every message" : "Picks a model for each message"}</small></span>
      <span aria-hidden="true">{open ? "▴" : "▾"}</span>
    </button>
    {open && <div className="model-options">
      <button type="button" data-keep aria-pressed={!value} onClick={() => choose("")}>
        <strong>Auto (best fit)</strong><small>Chooses by what you ask.</small>
      </button>
      {models?.map((m) => <button type="button" data-keep key={m.name} aria-pressed={value === m.name} onClick={() => choose(m.name)}>
        <strong>{m.name}{m.loaded && <span className="model-loaded"> ● loaded</span>}</strong>
        {m.about && <small>{m.about}</small>}
        <small>{facts(m)}</small>
        {m.auto_for.length > 0 && <small>Auto uses it for {m.auto_for.map((j) => JOBS[j]).join(", ")}</small>}
      </button>)}
      {!models && <button type="button" data-keep disabled><small>Loading…</small></button>}
      {models?.length === 0 && <button type="button" data-keep disabled><small>No models found. Is Ollama running?</small></button>}
      {onConfigure && <button type="button" onClick={() => { setOpen(false); onConfigure(); }}><small>Choose which model Auto uses…</small></button>}
    </div>}
  </div>;
}
