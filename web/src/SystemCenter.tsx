import { copyText } from "./clipboard";
import { useCallback, useEffect, useState } from "react";
import PerformanceAnalytics from "./PerformanceAnalytics";

type Part = { name: string; state: "ok" | "off" | "problem"; detail: string };
type Overview = {
  generated_at: string;
  host: {
    system: string; cpu_count: number | null; cpu_percent: number | null; uptime_seconds: number;
    memory: { total: number; used: number; used_percent: number; eshu: number | null };
    disk: { total: number; free: number; used_percent: number };
    vram_gb: number; context: number;
  };
  parts: Part[];
  storage: { folder: string; database_ok: boolean; counts: Record<string, number>; sizes: Record<string, number> };
  failures: { id: number; error: string; created_at: string; finished_at?: string }[];
};

const LABELS = { ok: "Working", off: "Not in use", problem: "Needs attention" };
const bytes = (n: number) => {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};
const duration = (s: number) => `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;

async function get(path: string) {
  const res = await fetch("/api/system" + path, { credentials: "same-origin", cache: "no-store" });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.detail || "Couldn't load system information.");
  return data;
}

function Meter({ label, percent, detail }: { label: string; percent: number | null; detail: string }) {
  return (
    <div className="card system-meter">
      <div className="row"><span>{label}</span><b>{percent == null ? "—" : `${Math.round(percent)}%`}</b></div>
      <progress max={100} value={percent ?? 0} aria-label={label} />
      <small>{detail}</small>
    </div>
  );
}

export default function SystemCenter() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [section, setSection] = useState<"status" | "performance">("status");
  const [log, setLog] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const desktop = !!(window as any).pywebview?.api?.desktop_key;  // not in a Portal, where the folder is on another computer

  const refresh = useCallback(async () => {
    setLoading(true);
    try { setData(await get("/overview")); setError(""); }
    catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    const load = () => { if (document.visibilityState === "visible") void refresh(); };
    load();
    const timer = window.setInterval(load, 30000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const showLog = () => get("/log").then((d) => setLog(d.text), (e) => setError(e.message));
  const openFolder = () => fetch("/api/system/open-data", { method: "POST", credentials: "same-origin" })
    .then((r) => { if (!r.ok) setNote("Couldn't open the folder."); }, () => setNote("Couldn't open the folder."));
  const copyReport = () => {
    if (!data) return;
    const h = data.host;
    const report = [
      `Eshu report, ${new Date().toLocaleString()}`,
      `${h.system}, ${h.cpu_count} cores, ${bytes(h.memory.total)} memory, ${h.vram_gb} GB graphics memory`,
      ...data.parts.map((p) => `${p.name}: ${LABELS[p.state]} (${p.name === "Remote access" ? "address hidden" : p.detail})`),
      `Database: ${data.storage.database_ok ? "ok" : "error"}`,
    ].join("\n");
    copyText(report).then(() => setNote("Report copied."), () => setNote("Couldn't copy the report."));
  };

  return <div className="list system-center">
    <div className="tabs" role="tablist" aria-label="System Center sections">
      <button role="tab" aria-selected={section === "status"} className={section === "status" ? "on" : ""} onClick={() => setSection("status")}>Status</button>
      <button role="tab" aria-selected={section === "performance"} className={section === "performance" ? "on" : ""} onClick={() => setSection("performance")}>Performance</button>
    </div>
    {section === "performance" ? <PerformanceAnalytics /> : <>
      <div className="row system-heading">
        <div>
          <h2>System Center</h2>
          {data && <p className="system-muted">{data.parts.some((p) => p.state === "problem") || !data.storage.database_ok ? "Something needs your attention." : "Eshu is working normally."} Updated {new Date(data.generated_at).toLocaleTimeString()}.</p>}
        </div>
        <button onClick={() => void refresh()} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button>
      </div>
      {error && <div className="card out" role="alert">{error}</div>}
      {!data && !error && <div className="card">Checking Eshu…</div>}
      {data && <>
        <div className="card system-parts">
          {[...data.parts].sort((a, b) => Number(b.state === "problem") - Number(a.state === "problem")).map((p) => <div className="system-part" key={p.name}>
            <i className={p.state} aria-hidden="true" />
            <div><b>{p.name}</b><small>{p.detail}</small></div>
            <span>{LABELS[p.state]}</span>
          </div>)}
        </div>

        <h3>This computer</h3>
        <div className="system-grid">
          <Meter label="Processor" percent={data.host.cpu_percent} detail={`${data.host.cpu_count ?? "?"} cores`} />
          <Meter label="Memory" percent={data.host.memory.used_percent} detail={`${bytes(data.host.memory.used)} of ${bytes(data.host.memory.total)}${data.host.memory.eshu ? `, Eshu uses ${bytes(data.host.memory.eshu)}` : ""}`} />
          <Meter label="Disk" percent={data.host.disk.used_percent} detail={`${bytes(data.host.disk.free)} free`} />
        </div>
        <p className="system-muted">{data.host.system}. {data.host.vram_gb ? `${data.host.vram_gb} GB graphics memory` : "No graphics card detected"}. Coding context limit {data.host.context.toLocaleString()} tokens. Eshu open for {duration(data.host.uptime_seconds)}.</p>

        <h3>Your data</h3>
        <div className="card">
          {Object.entries(data.storage.sizes).map(([name, size]) => <div className="row" key={name}><span>{name}</span><b>{bytes(size)}</b></div>)}
          <p className="system-muted">{Object.entries(data.storage.counts).map(([k, v]) => `${v.toLocaleString()} ${k}`).join(", ")}{data.storage.database_ok ? "" : " The database could not be read."}</p>
          <small className="system-path">{data.storage.folder}</small>
          <div className="row system-actions">
            {desktop && <button onClick={openFolder}>Open data folder</button>}
            <button onClick={copyReport}>Copy report</button>
            <button onClick={() => (log == null ? void showLog() : setLog(null))}>{log == null ? "View log" : "Hide log"}</button>
          </div>
          {note && <p role="status">{note}</p>}
          {log != null && <pre className="system-log">{log}</pre>}
        </div>

        {data.failures.length > 0 && <>
          <h3>Recent automation failures</h3>
          {data.failures.map((f) => <div className="card" key={f.id}>
            <div className="row"><b>Run #{f.id}</b><small>{f.finished_at || f.created_at}</small></div>
            <p>{f.error || "No error detail recorded."}</p>
          </div>)}
        </>}
      </>}
    </>}
  </div>;
}
