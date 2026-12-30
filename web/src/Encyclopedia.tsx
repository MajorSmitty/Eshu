import { useEffect, useState } from "react";
import { request } from "./knowledgeApi";

type Status = { state: "idle" | "downloading" | "building" | "failed"; percent: number; articles: number; error: string; installed: boolean; size: number; admin: boolean };

export default function Encyclopedia() {
  const [s, setS] = useState<Status>();
  const [problem, setProblem] = useState("");
  const load = () => request("/encyclopedia").then(setS, (e) => setProblem(e.message));
  const busy = s?.state === "downloading" || s?.state === "building";
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(load, 1500);
    return () => window.clearInterval(timer);
  }, [busy]);
  const run = (path: string) => { setProblem(""); request("/encyclopedia" + path, {}).then(load, (e) => setProblem(e.message)); };

  if (!s) return null;
  return <div className="card encyclopedia">
    <h3>General knowledge</h3>
    <p className="system-muted">An offline copy of Simple English Wikipedia. When a question names a subject it covers, Eshu gives the model that article. About 350 MB to download, and it needs 2 GB free while it is set up.</p>
    {busy ? <div role="status">
      <p>{s.state === "downloading" ? `Downloading… ${s.percent}%` : `Setting up… ${s.articles.toLocaleString()} articles so far`}</p>
      <progress max={100} value={s.state === "downloading" ? s.percent : undefined} />
      {s.admin && <button type="button" onClick={() => run("/cancel")}>Cancel</button>}
    </div> : <>
      {s.installed && <p role="status"><strong>Installed</strong> ({Math.round(s.size / 1048576)} MB). It works without the internet.</p>}
      {s.admin ? <div className="row">
        <button type="button" onClick={() => run("/download")}>{s.installed ? "Download a newer copy" : "Download"}</button>
        {s.installed && <button type="button" onClick={() => confirm("Remove the encyclopedia?") && run("/remove")}>Remove</button>}
      </div> : !s.installed && <p>Your Eshu admin can download it.</p>}
    </>}
    {(problem || s.error) && <p className="event-error" role="alert">{problem || s.error}</p>}
  </div>;
}
