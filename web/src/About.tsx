import { useEffect, useState } from "react";
import Markdown from "./Markdown";
import { request } from "./knowledgeApi";
import logo from "./eshu.png";

type Info = {
  version: string; creator: string; discord: string; feedback: string; releases: string; admin: boolean; can_install: boolean; installed_app: boolean; auto_check: boolean;
  progress: { state: string; percent: number; error: string } | null; last: { ok: boolean; message: string } | null;
};
type Found = { latest: string; newer: boolean; notes: string; page: string; size: number; downloadable: boolean };

export default function About() {
  const [info, setInfo] = useState<Info | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  const load = () => request("/about").then(setInfo);
  useEffect(() => { load().catch((e) => setError(e.message)); }, []);

  const state = info?.progress?.state ?? "idle";
  const running = ["downloading", "installing", "restarting"].includes(state);
  useEffect(() => {
    if (!running) return;
    // While Eshu restarts the requests fail; keep trying, then reload into the new version.
    const timer = window.setInterval(() => request("/about").then((next: Info) => {
      if (state === "restarting" && next.progress?.state === "idle") window.location.reload();
      else setInfo(next);
    }, () => setInfo((now) => now && { ...now, progress: { state: "restarting", percent: 100, error: "" } })), 1500);
    return () => window.clearInterval(timer);
  }, [running, state]);

  async function check() {
    setChecking(true); setError(""); setFound(null);
    try { setFound(await request("/about/check", {})); }
    catch (e) { setError((e as Error).message); }
    setChecking(false);
  }
  async function update() {
    if (!confirm(`Update ${(window as any).pywebview?.api?.portal_info ? "the main PC " : ""}to ${found!.latest}? Eshu will back up your data, close and reopen. Anything being written now will stop.`)) return;
    setError("");
    try { await request("/about/install", {}); await load(); }
    catch (e) { setError((e as Error).message); }
  }

  const inPortal = !!(window as any).pywebview?.api?.portal_info;

  if (!info) return <div className="list about-page">{error ? <p className="event-error" role="alert">{error}</p> : <p>Loading…</p>}</div>;
  return <div className="list about-page">
    <div className="about-head">
      <img src={logo} alt="" width={72} height={72} />
      <div><h2>Eshu</h2><p>Version {info.version}</p></div>
    </div>

    <div className="about-card">
      <h3>{inPortal ? "Updates for the main PC" : "Updates"}</h3>
      {inPortal && <p className="system-muted">These are for the computer that runs Eshu. This Portal is updated in Settings → Link.</p>}
      {info.last && !running && <p className={info.last.ok ? "about-good" : "event-error"} role="status">{info.last.message}</p>}
      {!info.releases ? <p className="system-muted">Updates aren't set up in this copy of Eshu yet.</p>
        : !info.admin ? <p className="system-muted">Your Eshu admin can check for and install updates.</p>
          : running ? <div role="status">
            <p>{state === "downloading" ? `Downloading… ${info.progress!.percent}%` : state === "installing" ? "Backing up and preparing…" : "Restarting Eshu. This can take a minute."}</p>
            <progress max={100} value={info.progress!.percent} />
          </div> : <>
            <button className="primary" disabled={checking} onClick={() => void check()}>{checking ? "Checking…" : "Check for updates"}</button>
            {found && !found.newer && <p className="about-good" role="status">You have the latest version.</p>}
            {found?.newer && <div className="about-new">
              <p><strong>Version {found.latest} is available</strong>{found.size > 0 && ` (${Math.round(found.size / 1048576)} MB)`}</p>
              {found.notes && <div className="about-notes"><Markdown text={found.notes} /></div>}
              {info.can_install && found.downloadable
                ? <button className="primary" onClick={() => void update()}>Update now</button>
                : <><p className="system-muted">{info.installed_app ? "Eshu can't replace its own files here, so download the new version and unzip it over the old one." : "This copy runs from source. Download the new version from the releases page."}</p>
                  <a className="about-button" href={found.page} target="_blank" rel="noreferrer">Open the download page</a></>}
            </div>}
          </>}
      {info.admin && info.releases && <>
        <label className="about-watch"><input type="checkbox" checked={info.auto_check} onChange={(e) => {
          const enabled = e.target.checked;
          request("/about/watch", { enabled }).then(() => setInfo((now) => now && { ...now, auto_check: enabled }), (x) => setError(x.message));
        }} /> Tell me when a new version is out</label>
        <p className="system-muted">Eshu asks GitHub once a day. Choose where the notice goes, including Discord, in Settings → Notifications.</p>
      </>}
      {state === "failed" && <p className="event-error" role="alert">{info.progress!.error}</p>}
      {error && <p className="event-error" role="alert">{error}</p>}
    </div>

    <div className="about-card">
      <h3>Feedback</h3>
      <p>Tell us what works well, what needs work and what you'd like next. The survey takes 5 to 8 minutes.</p>
      <a className="about-button" href={info.feedback} target="_blank" rel="noreferrer">Give feedback</a>
      <p className="system-muted">Opens a Google Form in your browser. Eshu sends nothing from your computer with it.</p>
    </div>

    <div className="about-card">
      <h3>Creator</h3>
      <p>Eshu was created by {info.creator}.</p>
      <a className="about-button discord" href={info.discord} target="_blank" rel="noreferrer">Join the creator's Discord</a>
    </div>
  </div>;
}
