import { FormEvent, useState } from "react";

async function post(path: string, body: object, headers: Record<string, string> = {}) {
  const res = await fetch("/api" + path, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
}

export default function Danger({ admin }: { admin: boolean }) {
  const [status, setStatus] = useState("");
  async function run(path: string, body: object, warning: string) {
    if (!confirm(warning)) return;
    setStatus("Erasing…");
    try { await post(path, body); window.location.reload(); }
    catch (e) { setStatus((e as Error).message); }
  }
  function nuke(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    run("/nuke", { ...Object.fromEntries(new FormData(e.currentTarget)), delete_backups: new FormData(e.currentTarget).has("delete_backups") },
      "Factory reset Eshu? ALL accounts except yours, and ALL chats, projects, notes, documents and settings data will be erased. This cannot be undone.");
  }
  // Only the desktop window has this bridge; phones and browsers don't.
  const desktop = (window as any).pywebview?.api;
  async function uninstall(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const deleteData = data.has("delete_data");
    if (!confirm(deleteData
      ? "Uninstall Eshu and delete ALL accounts, chats, notes, files and backups on this computer? This cannot be undone."
      : "Uninstall Eshu? Your data stays on this computer for next time.")) return;
    setStatus("Starting…");
    try {
      await post("/about/uninstall", { ...Object.fromEntries(data), delete_data: deleteData },
        { "X-Eshu-Desktop": await desktop.desktop_key() });
      setStatus("Eshu is closing to uninstall.");
    } catch (x) { setStatus((x as Error).message); }
  }
  return (
    <div className="list danger">
      <h2>Danger zone</h2>
      <button onClick={() => run("/wipe", {}, "Erase ALL of your chat history, including archived and journal chats? This cannot be undone.")}>
        Wipe my chat history
      </button>
      {admin && <details>
        <summary>Factory reset</summary>
        <form className="list" onSubmit={nuke}>
        <p className="system-muted">Erases every other account and everyone's data. Only your sign-in and the downloaded models stay.</p>
        <input name="password" type="password" placeholder="Your admin password" autoComplete="current-password" required />
        <input name="confirm" placeholder="Type NUKE" autoComplete="off" pattern="NUKE" required />
        <label><input type="checkbox" name="delete_backups" defaultChecked /> Also delete automatic backups</label>
        <button>Nuke everything</button>
      </form>
      </details>}
      {admin && desktop?.desktop_key && <details>
        <summary>Uninstall Eshu</summary>
        <form className="list" onSubmit={uninstall}>
        <p className="system-muted">Removes the Eshu program from this computer. Ollama and your downloaded models stay.</p>
        <input name="password" type="password" placeholder="Your admin password" autoComplete="current-password" required />
        <input name="confirm" placeholder="Type UNINSTALL" autoComplete="off" pattern="UNINSTALL" required />
        <label><input type="checkbox" name="delete_data" /> Also delete all accounts, chats, notes, files and backups</label>
        <button>Uninstall Eshu</button>
      </form>
      </details>}
      <p role="status">{status}</p>
    </div>
  );
}
