import { FormEvent, useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { copyText } from "./clipboard";
import { request } from "./knowledgeApi";
import logo from "./eshu.png";

type Device = { id: number; name: string; kind: string; created_at: string; last_seen: string; source: string; current: boolean };
type Status = { address: string; devices: Device[]; waiting: boolean; version: string };
type Progress = { state: string; percent: number; error: string; last: { ok: boolean; message: string } | null };
type PortalInfo = { version: string; can_update: boolean; address: string; host: string; username: string };

const KINDS: Record<string, string> = { portal: "Portal", pocket: "Pocket", browser: "Browser" };
const when = (iso: string) => iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "never";
const openSettings = (tab: string) => window.dispatchEvent(new CustomEvent("eshu-settings", { detail: tab }));

async function remove(path: string) {
  const res = await fetch("/api/link" + path, { method: "DELETE" });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "That didn't work. Try again.");
}

function Copy({ text, label }: { text: string; label: string }) {
  const [said, setSaid] = useState(label);
  return <button type="button" onClick={() => copyText(text).then(() => { setSaid("Copied"); setTimeout(() => setSaid(label), 2000); }, (e) => setSaid(e.message))}>{said}</button>;
}

/** Keeps a Portal on the same version as the main computer. */
function PortalUpdate({ portal, main, desktop }: { portal: PortalInfo; main: string; desktop: any }) {
  const [progress, setProgress] = useState<Progress | null>(null);
  const [problem, setProblem] = useState("");
  const [asking, setAsking] = useState(false);
  const running = ["downloading", "installing", "restarting"].includes(progress?.state ?? "");
  const load = () => desktop.update_progress?.().then(setProgress, () => {});
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(load, 1000);
    return () => clearInterval(timer);
  }, [running]);
  async function update() {
    setProblem(""); setAsking(true);
    try { const said = await desktop.update_portal(); if (said) setProblem(said); else await load(); }
    catch { setProblem("The update couldn't be started. Try again."); }
    setAsking(false);
  }

  const order = portal.version.localeCompare(main, undefined, { numeric: true });
  const failed = problem || (progress?.state === "failed" && progress.error);
  if (running) return <div role="status">
    <p>{progress!.state === "downloading" ? `Downloading… ${progress!.percent}%` : progress!.state === "installing" ? "Preparing…" : "Restarting the Portal. This can take a minute."}</p>
    <progress max={100} value={progress!.percent} />
  </div>;
  return <>
    {progress?.last && <p className={progress.last.ok ? "about-good" : "event-error"} role="status">{progress.last.message}</p>}
    {failed && <p className="event-error" role="alert">{failed}</p>}
    {order === 0 ? <p className="system-muted">Version {main}, the same as the main PC.</p>
      : order > 0 ? <p>This Portal has version {portal.version}, but the main PC still has {main}. Update the main PC in <button type="button" onClick={() => openSettings("About")}>Settings → About</button></p>
        : <>
          <p>The main PC has Eshu {main} and this Portal has {portal.version}.</p>
          {portal.can_update && desktop.update_portal
            ? <button type="button" className="send" disabled={asking} onClick={update}>{asking ? "Checking…" : "Update this Portal"}</button>
            : <p>Install {main} here from <a href="https://github.com/MajorSmitty/Eshu/releases" target="_blank" rel="noreferrer">GitHub</a>.</p>}
        </>}
  </>;
}

/** Settings > Link: codes for new devices, and the ones already linked to this account. */
export default function Link({ admin }: { admin: boolean }) {
  const [s, setS] = useState<Status | null>(null);
  const [code, setCode] = useState<{ code: string; ends: number } | null>(null);
  const [left, setLeft] = useState(0);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  const [portal, setPortal] = useState<PortalInfo | null>(null);
  const desktop = (window as any).pywebview?.api;

  const load = useCallback(() => request("/link").then((next: Status) => { setS(next); return next; }), []);
  const act = (work: Promise<unknown>) => { setError(""); return work.then(load).catch((e) => setError(e.message)); };
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);
  useEffect(() => { desktop?.portal_info?.().then(setPortal, () => {}); }, [desktop]);

  // While a code is showing, watch for the other device to use it.
  useEffect(() => {
    if (!code) return;
    const tick = () => {
      const seconds = Math.round((code.ends - Date.now()) / 1000);
      if (seconds <= 0) setCode(null);
      setLeft(seconds);
    };
    tick();
    const clock = setInterval(tick, 1000);
    const watch = setInterval(() => load().then((next) => {
      if (next.waiting || Date.now() > code.ends) return;
      const newest = [...next.devices].sort((a, b) => b.id - a.id)[0];
      setCode(null);
      if (newest) setDone(`${newest.name} is linked.`);
    }, () => {}), 3000);
    return () => { clearInterval(clock); clearInterval(watch); };
  }, [code, load]);

  async function make() {
    setError(""); setDone("");
    try {
      const made = await request("/link/code", {});
      setCode({ code: made.code, ends: Date.now() + made.seconds * 1000 });
      await load();
    } catch (e) { setError((e as Error).message); }
  }
  function rename(d: Device) {
    const name = prompt("Name for this device", d.name)?.trim();
    if (name) act(request(`/link/devices/${d.id}/rename`, { name }));
  }
  function unlink(d: Device) {
    if (confirm(d.current ? "Unlink the device you're using now? You'll be signed out here." : `Unlink ${d.name}? It is signed out right away.`))
      act(remove(`/devices/${d.id}`)).then(() => d.current && window.location.reload());
  }

  const url = s?.address && code ? `${s.address}/#link=${code.code}` : "";
  return (
    <div className="list phone-access">
      {error && <p className="err" role="alert">{error}</p>}

      {portal && <div className="card">
        <div className="discord-state on"><i /><strong>This computer is a Portal</strong></div>
        <p>You're using the Eshu on <b>{portal.host}</b> as {portal.username}. Models, chats and files stay on that computer.</p>
        {s && <PortalUpdate portal={portal} main={s.version} desktop={desktop} />}
        <div className="remote-actions"><button type="button" className="danger-outline"
          onClick={() => confirm("Stop using this computer as a Portal? Eshu will restart here. Nothing on the main computer is deleted.") && desktop.disconnect()}>Disconnect this computer</button></div>
      </div>}

      <div className="card">
        <h3>Link a device</h3>
        <p>Use this Eshu from another computer or phone without typing your password there. Models, chats and files stay on the main computer.</p>
        {done && <p className="about-good" role="status">{done}</p>}
        {s && !s.address && <p>Other devices can't reach this Eshu yet. {admin
          ? <>Turn on remote access first. <button type="button" onClick={() => openSettings("Remote Access")}>Open Remote Access</button></>
          : "Ask your Eshu admin to turn on Remote Access."}</p>}
        {code && url ? <>
          <div className="remote-connect">
            <div>
              <div className="remote-address"><small>Address</small><div><code>{s!.address}</code><Copy text={s!.address} label="Copy" /></div></div>
              <div className="remote-address"><small>Link code</small><div><code className="link-code">{code.code}</code><Copy text={code.code} label="Copy" /></div></div>
              <p className="system-muted">Works once, for {Math.max(0, Math.floor(left / 60))}:{String(Math.max(0, left % 60)).padStart(2, "0")} more. Anyone with this code can sign in as you, so don't share it.</p>
            </div>
            <figure className="remote-qr"><div><QRCodeSVG value={url} size={132} /></div><figcaption>Scan with a phone</figcaption></figure>
          </div>
          <ol>
            <li>Turn on Tailscale on the other device, with the same account.</li>
            <li><strong>Windows PC:</strong> install Eshu there and choose <strong>Portal PC</strong> when it first opens, then enter the address and code.</li>
            <li><strong>Phone or browser:</strong> scan the code, or <Copy text={url} label="copy the link" /> and open it there.</li>
          </ol>
          <div className="remote-actions">
            <button type="button" onClick={make}>New code</button>
            <button type="button" onClick={() => { setCode(null); act(remove("/code")); }}>Cancel</button>
          </div>
        </> : <button type="button" className="send" disabled={!s?.address} onClick={make}>Create link code</button>}
      </div>

      <div className="card">
        <h3>Linked devices</h3>
        {s && !s.devices.length && <p className="system-muted">None yet.</p>}
        <ul className="remote-sessions">
          {s?.devices.map((d) => <li key={d.id}>
            <span><strong>{d.name}<span className="remote-tag">{KINDS[d.kind] ?? d.kind}</span>{d.current && <span className="remote-tag">This one</span>}</strong>
              <small>Last used {when(d.last_seen)} · linked {when(d.created_at)}</small></span>
            <span className="link-actions"><button type="button" onClick={() => rename(d)}>Rename</button>
              <button type="button" onClick={() => unlink(d)}>Unlink</button></span>
          </li>)}
        </ul>
        <p className="system-muted">Changing your password unlinks every other device.</p>
      </div>

      {desktop?.open_connect && <details className="card">
        <summary>Use this computer as a Portal instead</summary>
        <p>Do this on a second computer, to use the Eshu on your main one. Eshu's own data here is kept but paused until you disconnect.</p>
        <button type="button" onClick={() => desktop.open_connect()}>Connect to another Eshu</button>
      </details>}
    </div>
  );
}

/** What a link or a Portal put after the # in the address. Removed right away, so it isn't kept in the history. */
export const arrival = (() => {
  const found = window.location.hash.match(/^#(link|enter)=([\w-]+)$/);
  if (found) window.history.replaceState(null, "", window.location.pathname);
  return found ? { kind: found[1], value: found[2] } : null;
})();
// Opening a link in a tab that already shows Eshu changes only the part after #.
window.addEventListener("hashchange", () => { if (/^#(link|enter)=/.test(window.location.hash)) window.location.reload(); });

/** Shown when a link is opened in a browser. It asks first, so opening a stranger's link can't sign anyone in. */
export function LinkBrowser({ code, onLinked, onSkip }: { code: string; onLinked: () => void; onSkip: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const name = String(new FormData(e.currentTarget).get("name"));
    setBusy(true); setError("");
    try { await request("/link/pair", { code, name, kind: "browser" }); onLinked(); }
    catch (x) { setError((x as Error).message); setBusy(false); }
  }
  return (
    <form className="login" onSubmit={submit}>
      <img src={logo} alt="" /><h1>Link this device?</h1>
      <p className="system-muted">It will be signed in to the account that made the link. Continue only if you made it yourself.</p>
      <input name="name" placeholder="Name for this device (optional)" aria-label="Name for this device" maxLength={60} />
      <button className="send" disabled={busy}>{busy ? "Linking…" : "Link this device"}</button>
      <button type="button" onClick={onSkip}>Not now</button>
      <p className="err" role="alert">{error}</p>
    </form>
  );
}
