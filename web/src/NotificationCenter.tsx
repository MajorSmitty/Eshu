import { useEffect, useState } from "react";
import { notifications } from "./Bell";

type Channel = "app" | "windows" | "discord";
type Route = Record<Channel, boolean>;
type Settings = {
  routes: Record<string, Route>; events: { key: string; label: string }[];
  windows: boolean; discord: { configured: boolean; connected: boolean };
};

export default function NotificationCenter() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const fail = (e: unknown) => { setStatus(""); setError((e as Error).message); };
  const load = () => notifications("/preferences").then(setSettings, fail);
  useEffect(() => { void load(); }, []);

  if (!settings) return <div className="list notification-center">{error ? <div className="card out" role="alert">{error}</div> : <p className="system-muted">Loading…</p>}</div>;

  const channels: [Channel, string][] = [["app", "Bell"], ...(settings.windows ? [["windows", "Windows pop-up"] as [Channel, string]] : []), ["discord", "Discord DM"]];
  function set(key: string, channel: Channel, on: boolean) {
    const route = { ...settings!.routes[key], [channel]: on };
    setSettings({ ...settings!, routes: { ...settings!.routes, [key]: route } });
    setError("");
    notifications("/preferences", "PUT", { routes: { [key]: route } }).then(() => setStatus("Saved"), (e) => { fail(e); void load(); });
  }
  const test = (path: string, done: string) => { setError(""); notifications(path, "POST", {}).then(() => setStatus(done), fail); };
  const { connected, configured } = settings.discord;

  return <div className="list notification-center">
    <div><h2>Notifications</h2><p className="system-muted">Tick where each kind of event should reach you. Read them from the bell at the top.{settings.windows && " Windows pop-ups also appear on your Portals."}</p></div>
    {error && <div className="card out" role="alert">{error}</div>}
    <section className="card notification-settings">
      <table className="notification-grid">
        <thead><tr><th scope="col">Event</th>{channels.map(([c, label]) => <th scope="col" key={c}>{label}</th>)}</tr></thead>
        <tbody>{settings.events.map(({ key, label }) => <tr key={key}>
          <th scope="row">{label}</th>
          {channels.map(([c, name]) => <td key={c}><input type="checkbox" aria-label={`${label}: ${name}`} checked={settings.routes[key][c]} onChange={(e) => set(key, c, e.target.checked)} /></td>)}
        </tr>)}</tbody>
      </table>
      <p className="system-muted" role="status">{status}</p>
    </section>
    <section className="card notification-settings">
      <h3>Check delivery</h3>
      <p className="system-muted">{connected ? "Discord: connected. Messages go to the bot owner by direct message. Type /markread there to clear the bell."
        : configured ? "Discord: your bot is set up but not connected right now." : "Discord: set up your bot in Settings → Discord to get messages there."}</p>
      <div className="row">
        <button disabled={!connected} onClick={() => test("/discord/test", "Test message sent")}>Send test DM</button>
        {settings.windows && <button onClick={() => test("/windows/test", "Test pop-up sent")}>Show test pop-up</button>}
      </div>
    </section>
  </div>;
}
