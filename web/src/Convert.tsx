import { DragEvent, useEffect, useRef, useState } from "react";

type Item = {
  key: number; file: File; targets: string[] | null; kind: string; target: string;
  status: "" | "working" | "done" | "error"; message: string; url?: string; name?: string;
};

const ext = (name: string) => name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
const bytes = (n: number) => n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;

async function send(path: string, form: FormData) {
  const response = await fetch(path, { method: "POST", body: form });
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail || "Couldn't convert that file.");
  const named = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get("Content-Disposition") ?? "");
  return { url: URL.createObjectURL(await response.blob()), name: named ? decodeURIComponent(named[1]) : "converted" };
}

function save(url: string, name: string) {
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
}

export default function Convert() {
  const [items, setItems] = useState<Item[]>([]);
  const [limit, setLimit] = useState(100);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [maxSize, setMaxSize] = useState("0");
  const [quality, setQuality] = useState("0");
  const [bitrate, setBitrate] = useState("0");
  const [pages, setPages] = useState("");
  const [combined, setCombined] = useState<{ url: string; name: string } | null>(null);
  const count = useRef(0);
  const latest = useRef(items);
  latest.current = items;
  useEffect(() => () => latest.current.forEach((i) => i.url && URL.revokeObjectURL(i.url)), []);

  const patch = (key: number, part: Partial<Item>) => setItems((list) => list.map((i) => i.key === key ? { ...i, ...part } : i));

  async function add(files: FileList | File[]) {
    setStatus(""); setCombined(null);
    const fresh: Item[] = Array.from(files).map((file) => ({ key: ++count.current, file, targets: null, kind: "", target: "", status: "", message: "" }));
    setItems((list) => [...list, ...fresh]);
    for (const item of fresh) {
      try {
        const response = await fetch("/api/convert/targets?ext=" + encodeURIComponent(ext(item.file.name)));
        if (!response.ok) throw new Error("Couldn't check that file. Try again.");
        const found = await response.json();
        setLimit(found.limit_mb);
        const why = item.file.size > found.limit_mb * 1024 * 1024 ? `Over the ${found.limit_mb} MB limit.`
          : found.needs_office ? "Office files need LibreOffice. Install it, then quit and reopen Eshu."
            : found.targets.length ? "" : "Eshu can't convert this type of file.";
        patch(item.key, { targets: why ? [] : found.targets, kind: found.kind, target: found.targets[0] ?? "", status: why ? "error" : "", message: why });
      } catch (e) { patch(item.key, { targets: [], status: "error", message: (e as Error).message }); }
    }
  }

  const ready = items.filter((i) => i.targets?.length);
  const has = (test: (i: Item) => boolean) => ready.some(test);
  const combinable = items.length > 1 && items.every((i) => (i.kind === "image" || i.kind === "pdf") && i.targets?.length);
  const images = has((i) => i.kind === "image" && i.target !== "mp4");
  const video = has((i) => (i.kind === "video" || i.target === "mp4") && !["mp3", "wav", "m4a"].includes(i.target));
  const audio = has((i) => ["mp3", "m4a", "aac", "ogg"].includes(i.target));
  const pdfs = has((i) => i.kind === "pdf");

  async function convertAll() {
    setBusy(true); setStatus("");
    const todo = latest.current.filter((i) => i.targets?.length);
    for (const item of todo) {
      if (item.url) URL.revokeObjectURL(item.url);
      patch(item.key, { status: "working", message: "", url: undefined });
      const form = new FormData();
      form.append("file", item.file); form.append("target", item.target);
      form.append("max_size", maxSize); form.append("quality", quality); form.append("bitrate", bitrate);
      if (item.kind === "pdf") form.append("pages", pages);
      try {
        const done = await send("/api/convert", form);
        patch(item.key, { status: "done", ...done });
        if (todo.length === 1) save(done.url, done.name);
      } catch (e) { patch(item.key, { status: "error", message: (e as Error).message }); }
    }
    setBusy(false);
  }

  async function combine() {
    setBusy(true); setStatus("Combining…"); setCombined(null);
    const form = new FormData();
    items.forEach((i) => form.append("files", i.file));
    try { const done = await send("/api/convert/combine", form); setCombined(done); save(done.url, done.name); setStatus("Combined into one PDF."); }
    catch (e) { setStatus((e as Error).message); }
    setBusy(false);
  }

  function shift(index: number, by: number) {
    setCombined(null);
    setItems((list) => { const next = [...list]; [next[index], next[index + by]] = [next[index + by], next[index]]; return next; });
  }
  function drop(e: DragEvent) {
    e.preventDefault(); setOver(false);
    if (!busy && e.dataTransfer.files.length) void add(e.dataTransfer.files);
  }

  const done = items.filter((i) => i.status === "done" && i.url);
  return <div className="convert-page" onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }} onDrop={drop}>
    <h2>Convert</h2>
    <label className={"convert-drop" + (over ? " over" : "")}>
      <strong>Drop files here or click to choose</strong>
      <span>Documents, pictures, audio, video, PDF, CSV and JSON. Up to {limit} MB each. Everything stays on this computer.</span>
      <input type="file" multiple disabled={busy} onChange={(e) => { if (e.target.files) void add(Array.from(e.target.files)); e.target.value = ""; }} />
    </label>

    {!!items.length && <ul className="convert-list">
      {items.map((item, index) => <li key={item.key}>
        <div className="convert-name"><strong>{item.file.name}</strong>
          <small className={item.status === "error" ? "event-error" : ""}>{item.message || (item.status === "working" ? "Converting…" : item.status === "done" ? `Ready: ${item.name}` : bytes(item.file.size))}</small></div>
        {!!item.targets?.length && <select aria-label={`Convert ${item.file.name} to`} value={item.target} disabled={busy}
          onChange={(e) => patch(item.key, { target: e.target.value, status: "", url: undefined, message: "" })}>
          {item.targets.map((t) => <option key={t} value={t}>{item.kind === "pdf" && t === "pdf" ? "PDF (chosen pages)" : t === "png" && item.kind === "pdf" ? "PNG (one per page)" : t.toUpperCase()}</option>)}
        </select>}
        {item.status === "done" && <button className="primary" onClick={() => save(item.url!, item.name!)}>Download</button>}
        {combinable && <><button aria-label={`Move ${item.file.name} up`} disabled={busy || !index} onClick={() => shift(index, -1)}>↑</button>
          <button aria-label={`Move ${item.file.name} down`} disabled={busy || index === items.length - 1} onClick={() => shift(index, 1)}>↓</button></>}
        <button aria-label={`Remove ${item.file.name}`} disabled={busy} onClick={() => { setCombined(null); setItems((list) => list.filter((i) => i.key !== item.key)); }}>✕</button>
      </li>)}
    </ul>}

    {(images || video || audio || pdfs) && <div className="convert-options">
      {(images || video) && <label>Largest side<select value={maxSize} onChange={(e) => setMaxSize(e.target.value)}>
        <option value="0">Keep size</option><option value="3840">3840 px</option><option value="1920">1920 px</option><option value="1280">1280 px</option><option value="640">640 px</option></select></label>}
      {has((i) => ["jpg", "webp"].includes(i.target)) && <label>Picture quality<select value={quality} onChange={(e) => setQuality(e.target.value)}>
        <option value="0">Normal</option><option value="95">High</option><option value="55">Smaller file</option></select></label>}
      {audio && <label>Audio quality<select value={bitrate} onChange={(e) => setBitrate(e.target.value)}>
        <option value="0">Normal</option><option value="320">Best (320 kbps)</option><option value="192">Good (192 kbps)</option><option value="96">Smaller file (96 kbps)</option></select></label>}
      {pdfs && <label>PDF pages<input value={pages} onChange={(e) => setPages(e.target.value)} placeholder="All, or 1-3, 5" /></label>}
    </div>}

    {!!items.length && <div className="convert-actions">
      <button className="primary" disabled={busy || !ready.length} onClick={() => void convertAll()}>{busy ? "Working…" : ready.length > 1 ? `Convert ${ready.length} files` : "Convert"}</button>
      {combinable && <button disabled={busy} onClick={() => void combine()}>Combine into one PDF</button>}
      {done.length > 1 && <button onClick={() => done.forEach((i, n) => window.setTimeout(() => save(i.url!, i.name!), n * 300))}>Download all</button>}
      {combined && <button onClick={() => save(combined.url, combined.name)}>Download combined PDF</button>}
      <button disabled={busy} onClick={() => { setItems([]); setStatus(""); setCombined(null); }}>Clear</button>
    </div>}
    {status && <p role="status">{status}</p>}
  </div>;
}
