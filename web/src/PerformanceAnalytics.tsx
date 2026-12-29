import { useCallback, useEffect, useState } from "react";

type Analytics = {
  generated_at: string; window: string;
  model: { total: number; succeeded: number; avg_ms: number; max_ms: number; tokens: number; avg_tps: number };
  models: { model: string; requests: number; avg_ms: number; avg_tps: number; tokens: number }[];
  recent_model_turns: { model: string; mode: string; duration_ms: number; tokens?: number; tokens_per_sec?: number; succeeded: number; created_at: string }[];
  api: { total: number; avg_ms: number; errors: number; client_errors: number };
  slow_routes: { route: string; requests: number; avg_ms: number; errors: number }[];
  automation: { total: number; successes: number; failures: number; avg_ms: number };
  discord: { total: number; successes: number; failures: number };
  resource_history: { cpu_load?: number; memory_percent?: number; disk_percent?: number; sampled_at: string }[];
};
const ms = (n?: number) => n == null ? "—" : n >= 1000 ? `${(n / 1000).toFixed(2)} s` : `${Math.round(n)} ms`;
const pct = (a: number, b: number) => b ? `${Math.round(a * 100 / b)}%` : "—";
function Card({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return <div className="card system-metric"><span className="system-muted">{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</div>;
}
export default function PerformanceAnalytics() {
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    setBusy(true);
    try {
      const r = await fetch("/api/analytics/overview", { credentials: "same-origin", cache: "no-store", signal });
      if (!r.ok) { const b = await r.json().catch(() => null); throw new Error(b?.detail || `Analytics request failed (${r.status})`); }
      setData(await r.json()); setError("");
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) setError(e instanceof Error ? e.message : "Unable to load analytics.");
    } finally { if (!signal?.aborted) setBusy(false); }
  }, []);
  useEffect(() => {
    let controller: AbortController | null = null;
    const load = () => { if (document.visibilityState !== "visible") return; controller?.abort(); controller = new AbortController(); void refresh(controller.signal); };
    load();
    const timer = window.setInterval(load, 60000);
    document.addEventListener("visibilitychange", load);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", load); controller?.abort(); };
  }, [refresh]);
  return <div className="list">
    <div className="row system-heading"><div><h2>Performance Analytics</h2><p className="system-muted">Operational telemetry only. No prompts, message content, or response text are stored.</p></div><button onClick={() => void refresh()} disabled={busy}>{busy ? "Refreshing…" : "Refresh"}</button></div>
    {error && <div className="card out" role="alert">{error}</div>}
    {!data && !error && <div className="card">Loading performance data…</div>}
    {data && <>
      <p className="system-muted">{data.window} · Updated {new Date(data.generated_at).toLocaleTimeString()}</p>
      <h3>AI model performance · last 7 days</h3>
      <div className="system-grid">
        <Card label="Model requests" value={data.model.total.toLocaleString()} detail={`${pct(data.model.succeeded, data.model.total)} completed successfully`} />
        <Card label="Average response time" value={ms(data.model.avg_ms)} detail={`Longest: ${ms(data.model.max_ms)}`} />
        <Card label="Generated tokens" value={data.model.tokens.toLocaleString()} detail="Aggregate token count reported by Ollama" />
        <Card label="Average generation speed" value={data.model.avg_tps ? `${data.model.avg_tps} tok/s` : "—"} detail="Ollama evaluation speed when reported" />
      </div>
      <h3>Model breakdown</h3>
      {data.models.length ? <div className="card system-counts">{data.models.map(m => <div key={m.model}><b>{m.model}</b><span>{m.requests} requests · {ms(m.avg_ms)} avg · {m.avg_tps ? `${m.avg_tps} tok/s` : "speed unavailable"} · {m.tokens.toLocaleString()} tokens</span></div>)}</div> : <p className="system-muted">No model turns recorded yet. New chat turns will populate these metrics.</p>}
      <h3>API performance · last 24 hours</h3>
      <div className="system-grid">
        <Card label="API requests" value={data.api.total.toLocaleString()} />
        <Card label="Average API latency" value={ms(data.api.avg_ms)} />
        <Card label="Server errors (5xx)" value={data.api.errors.toLocaleString()} />
        <Card label="Client errors (4xx)" value={data.api.client_errors.toLocaleString()} />
      </div>
      <h3>Slowest API routes</h3>
      {data.slow_routes.length ? <div className="card system-counts">{data.slow_routes.map(r => <div key={r.route}><b>{r.route}</b><span>{r.requests} requests · {ms(r.avg_ms)} average · {r.errors} server errors</span></div>)}</div> : <p className="system-muted">No API traffic recorded yet.</p>}
      <h3>Automation and Discord delivery · last 7 days</h3>
      <div className="system-grid">
        <Card label="Automation runs" value={data.automation.total.toLocaleString()} detail={`${data.automation.successes} successful · ${data.automation.failures} failed`} />
        <Card label="Average automation runtime" value={ms(data.automation.avg_ms)} detail="Based on recorded start and finish times" />
        <Card label="Discord notifications" value={data.discord.total.toLocaleString()} detail={`${data.discord.successes} delivered · ${data.discord.failures} failed`} />
        <Card label="Discord delivery success" value={pct(data.discord.successes, data.discord.total)} detail="Only delivery attempts made by this version" />
      </div>
      <h3>System resource history · last 24 hours</h3>
      {data.resource_history.length ? <div className="card system-counts">{data.resource_history.slice(-24).map((r, i) => <div key={`${r.sampled_at}-${i}`}><b>{new Date(r.sampled_at + (r.sampled_at.endsWith("Z") ? "" : "Z")).toLocaleTimeString()}</b><span>Processor {r.cpu_load == null ? "—" : `${Math.round(r.cpu_load)}%`} · Memory {r.memory_percent == null ? "—" : `${r.memory_percent}%`} · Disk {r.disk_percent == null ? "—" : `${r.disk_percent}%`}</span></div>)}</div> : <p className="system-muted">Resource history will appear as System Center records periodic samples (up to every five minutes).</p>}
      <h3>Recent AI requests</h3>
      {data.recent_model_turns.length ? <div className="card system-counts">{data.recent_model_turns.map((r, i) => <div key={`${r.created_at}-${i}`}><b>{r.model}</b><span>{r.mode} · {ms(r.duration_ms)} · {r.tokens ?? "—"} tokens · {r.tokens_per_sec ? `${r.tokens_per_sec} tok/s` : "speed unavailable"} · {r.succeeded ? "success" : "failed"} · {new Date(r.created_at + (r.created_at.endsWith("Z") ? "" : "Z")).toLocaleString()}</span></div>)}</div> : <p className="system-muted">No recent model requests.</p>}
    </>}
  </div>;
}
