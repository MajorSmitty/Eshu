import { useEffect, useState } from "react";

type Computer = { startup: boolean | null; keep_running: boolean | null; notifications?: boolean | null };

/** Settings for the PC itself. Only the desktop window can change them, so phones don't see this card. */
export default function ThisComputer() {
  const [computer, setComputer] = useState<Computer | null>(null);
  const [error, setError] = useState("");
  const bridge = () => (window as any).pywebview?.api;

  useEffect(() => {
    const load = () => bridge()?.computer?.().then(setComputer, () => {});
    load();
    window.addEventListener("pywebviewready", load);
    return () => window.removeEventListener("pywebviewready", load);
  }, []);

  const portal = !!bridge()?.portal_info;
  if (!computer || (computer.startup === null && computer.keep_running === null)) return null;
  const change = (name: "set_startup" | "set_keep_running" | "set_notifications", on: boolean) => {
    setError("");
    bridge()[name](on).then(setComputer, () => setError("Windows didn't allow that change."));
  };
  return <div className="card">
    <h2>This computer</h2>
    {computer.startup !== null && <label className="check"><input type="checkbox" checked={computer.startup} onChange={(e) => change("set_startup", e.target.checked)} />
      <span>Start Eshu when Windows starts<small>{portal ? "It waits in the system tray and shows your notifications." : "It waits in the system tray, so your phone, automations and Discord bot work right away."}</small></span></label>}
    {computer.keep_running !== null && <label className="check"><input type="checkbox" checked={computer.keep_running} onChange={(e) => change("set_keep_running", e.target.checked)} />
      <span>Keep running when I close the window<small>Turn this off to quit Eshu when the window closes.</small></span></label>}
    {computer.notifications != null && <label className="check"><input type="checkbox" checked={computer.notifications} onChange={(e) => change("set_notifications", e.target.checked)} />
      <span>Show Windows notifications on this computer<small>For your account on the main Eshu. Choose which events in Settings → Notifications.</small></span></label>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
