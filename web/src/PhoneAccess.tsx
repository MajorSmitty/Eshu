import { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { copyText } from "./clipboard";

type Status = {
  port: number; saved_port: number; installed: boolean; signed_in: boolean; enabled: boolean;
  url: string | null; error?: string; secure: { available: boolean; enabled: boolean; url: string | null };
};
type Session = { id: string; device: string; linked: boolean; source: string; last_seen: string; current: boolean };

const DOWNLOAD = "https://tailscale.com/download";
const CERTIFICATES = "https://login.tailscale.com/admin/dns";
const External = ({ url, children }: { url: string; children?: string }) =>
  <a href={url} target="_blank" rel="noreferrer">{children ?? url}</a>;

function QR({ url, caption }: { url: string; caption: string }) {
  return (
    <figure className="remote-qr">
      <div><QRCodeSVG value={url} size={132} /></div>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

function Address({ url, label }: { url: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="remote-address">
      <small>{label}</small>
      <div>
        <code>{url}</code>
        <button type="button" onClick={() => copyText(url).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }, () => {})}>
          {copied ? "Copied" : "Copy"}</button>
      </div>
    </div>
  );
}

const when = (iso: string) => iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "earlier";

export default function PhoneAccess() {
  const [s, setS] = useState<Status | null>(null);
  const [port, setPort] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [sessions, setSessions] = useState<Session[]>([]);
  // The window on this computer has a local address; anything else got here through remote access.
  const away = !["127.0.0.1", "localhost"].includes(window.location.hostname);

  const call = useCallback(async (path = "", body?: object | null) => {
    setBusy(true);
    setProblem("");
    try {
      const res = await fetch("/api/phone" + path, {
        credentials: "include",
        ...(body !== undefined && {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: body ? JSON.stringify(body) : undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the port number.");
      setS(data);
      setPort(String(data.saved_port));
      setProblem(data.error ?? "");
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  const loadSessions = useCallback(async () => {
    const res = await fetch("/api/auth/sessions", { credentials: "include" });
    if (res.ok) setSessions(await res.json());
  }, []);
  useEffect(() => { call(); loadSessions(); }, [call, loadSessions]);

  async function signOut(id: string) {
    await fetch("/api/auth/sessions/" + id, { method: "DELETE", credentials: "include" });
    loadSessions();
  }

  const on = !!s && (s.enabled || s.secure.enabled);
  const best = s?.secure.enabled && s.secure.url ? s.secure.url : s?.enabled ? s.url : null;
  const [state, detail] = !s ? ["Checking…", ""]
    : !s.installed ? ["Tailscale isn't installed", "Install it on this computer to use Eshu from other devices."]
    : !s.signed_in ? ["Tailscale isn't signed in", "Open Tailscale on this computer, sign in, then press Check again."]
    : on ? ["Remote access is on", "Your devices can reach Eshu while it's running on this computer."]
    : ["Remote access is off", "Only this computer can use Eshu."];

  const off = (path: string) => {
    if (away && !confirm("You're connected from another device. Turning this off may disconnect you, and you'd have to turn it back on at the computer. Continue?")) return;
    call(path, null);
  };

  return (
    <div className="list phone-access">
      {problem && <p className="err" role="alert">{problem}</p>}

      <div className="card">
        <div className={"discord-state" + (on ? " on" : "")}><i /><strong>{state}</strong></div>
        <p>{detail}</p>
        {best && <div className="remote-connect">
          <div>
            {s!.secure.enabled && s!.secure.url && <Address url={s!.secure.url} label="Secure address (voice typing works)" />}
            {s!.enabled && s!.url && <Address url={s!.url} label={s!.secure.enabled ? "IP address" : "Address"} />}
            <p className="system-muted">Turn Tailscale on over there, then scan the code or type the address.</p>
          </div>
          <QR url={best} caption="Scan to open Eshu" />
        </div>}
        <div className="remote-actions">
          {s && !s.enabled && <button type="button" className="send" disabled={busy || !s.signed_in} onClick={() => call("/enable", null)}>{on ? "Also allow the IP address" : "Turn on remote access"}</button>}
          {on && <button type="button" className="danger-outline" disabled={busy} onClick={() => off("/disable")}>Turn off</button>}
          <button type="button" disabled={busy} onClick={() => call()}>Check again</button>
        </div>
      </div>

      {s?.signed_in && <div className="card">
        <h3>Secure address <span className="remote-tag">Optional</span></h3>
        <p>An https:// address. Voice typing needs it, and it lets Eshu show each device's own address in the list below.</p>
        {s.secure.enabled
          ? <button type="button" disabled={busy} onClick={() => off("/secure/disable")}>Turn off the secure address</button>
          : s.secure.available
            ? <button type="button" disabled={busy} onClick={() => call("/secure/enable", null)}>Turn on the secure address</button>
            : <ol>
                <li>Open <External url={CERTIFICATES}>your Tailscale DNS settings</External> and turn on <strong>HTTPS Certificates</strong> (MagicDNS must be on).</li>
                <li>Come back here and press <strong>Check again</strong>.</li>
              </ol>}
        {!s.secure.enabled && <small>Certificates are listed in a public log, so your computer's name and your Tailscale network name can be seen there. Eshu still isn't reachable from the public internet.</small>}
      </div>}

      {!(s?.enabled || s?.secure.enabled) && <div className="card">
        <h3>Setting up</h3>
        <ol>
          <li>Install Tailscale on this computer and sign in. <External url={DOWNLOAD}>Download Tailscale</External></li>
          <li>Install it on your phone or other computer and sign in with the same account.</li>
          <li>Press <strong>Turn on remote access</strong> above.</li>
        </ol>
        <QR url={DOWNLOAD} caption="Scan to get Tailscale on your phone" />
      </div>}
      {on && <details className="card">
        <summary>Add another device</summary>
        <p>Install Tailscale on it and sign in with the same account, then open the address above. <strong>Settings → Link</strong> can sign it in without a password. On a phone, use your browser's <strong>Add to Home Screen</strong> to get an Eshu icon.</p>
        <QR url={DOWNLOAD} caption="Scan to get Tailscale (not the Eshu address)" />
      </details>}

      <div className="card">
        <h3>Where you're signed in</h3>
        <ul className="remote-sessions">
          {sessions.map((d) => <li key={d.id}>
            <span><strong>{d.device}{d.linked && <span className="remote-tag">Linked</span>}{d.current && <span className="remote-tag">This one</span>}</strong>
              <small>{[d.source, "active " + when(d.last_seen)].filter(Boolean).join(" · ")}</small></span>
            {!d.current && <button type="button" onClick={() => signOut(d.id)}>{d.linked ? "Unlink" : "Sign out"}</button>}
          </li>)}
        </ul>
        {sessions.length > 2 && <button type="button" onClick={() => confirm("Sign out every other device? Linked devices are unlinked too.") && signOut("others")}>Sign out all others</button>}
      </div>

      <details className="card">
        <summary>Advanced: port</summary>
        <p>Eshu is using port {s?.port}. Change it only if something else on this computer needs that number.</p>
        <label>Port <input type="number" min={1024} max={65535} value={port} onChange={(e) => setPort(e.target.value)} /></label>{" "}
        <button type="button" disabled={busy || !port} onClick={() => call("/port", { port: Number(port) })}>Save port</button>
        {s && s.saved_port !== s.port && (
          <p>Quit Eshu from the tray and reopen it to use port {s.saved_port}, then turn on remote access again.</p>
        )}
      </details>
    </div>
  );
}
