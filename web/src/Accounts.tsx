import { FormEvent, useEffect, useState } from "react";

type Account = { id: number; username: string; role: string; you: boolean; last_seen: string | null };
const seen = (at: string | null) => at ? "Last active " + new Date(at.replace(" ", "T") + "Z").toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "Not active yet";

async function req(path: string, body?: object) {
  const res = await fetch("/api" + path, body && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
  return data;
}

export default function Accounts() {
  const [users, setUsers] = useState<Account[]>([]);
  const [editing, setEditing] = useState<number>();
  const [status, setStatus] = useState("");
  const load = () => req("/admin/users").then(setUsers, (e) => setStatus(e.message));
  useEffect(() => { load(); }, []);

  async function act(work: () => Promise<unknown>, done: string) {
    try { await work(); setStatus(done); setEditing(undefined); await load(); return true; }
    catch (e) { setStatus((e as Error).message); return false; }
  }
  const create = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const { confirm: again, ...values } = Object.fromEntries(new FormData(form));
    if (values.password !== again) { setStatus("The new passwords don't match."); return; }
    if (await act(() => req("/auth/register", values), "Account created")) form.reset();
  };

  return (
    <>
      <h2>Accounts</h2>
      <p role="status">{status}</p>
      {users.map((u) => <div key={u.id} className="card user-card">
        <div className="row">
          <span><b>{u.username}</b>{u.you ? " (you)" : ""}<small>{seen(u.last_seen)}</small></span>
          {!u.you && <select aria-label={`Role of ${u.username}`} value={u.role} onChange={(e) => {
            const role = e.target.value;
            if (confirm(role === "admin" ? `Make ${u.username} an admin? Admins can manage every account, backups and remote access.` : `Make ${u.username} a regular user?`))
              act(() => req(`/admin/users/${u.id}/role`, { role }), "Role changed");
          }}><option value="user">user</option><option value="admin">admin</option></select>}
          {u.you && <span className="system-muted">{u.role}</span>}
        </div>
        {u.you
          ? <p className="system-muted">Change your own password under Settings → General.</p>
          : <div className="user-actions">
            <button onClick={() => setEditing(editing === u.id ? undefined : u.id)}>Change password</button>
            <button onClick={() => confirm(`Sign ${u.username} out on every device?`)
              && act(() => req(`/admin/users/${u.id}/signout`, {}), "Signed out everywhere")}>Sign out everywhere</button>
            <button onClick={() => confirm(`Erase all of ${u.username}'s data? Chats, projects, notes, documents and memory are deleted. The account stays. This cannot be undone.`)
              && act(() => req(`/admin/users/${u.id}/erase`, {}), "Data erased")}>Erase data</button>
            <button onClick={() => confirm(`Delete ${u.username} and all of their chats, projects and notes? This cannot be undone.`)
              && act(() => req(`/admin/users/${u.id}/delete`, {}), "Account deleted")}>Delete</button>
          </div>}
        {editing === u.id && <form className="list" onSubmit={async (e) => {
          e.preventDefault();
          const values = new FormData(e.currentTarget);
          if (values.get("password") !== values.get("confirm")) { setStatus("The new passwords don't match."); return; }
          await act(() => req(`/admin/users/${u.id}/password`, { password: values.get("password") }), "Password changed");
        }}>
          <input name="password" type="password" placeholder="New password (8+ characters)" minLength={8} autoComplete="new-password" required />
          <input name="confirm" type="password" placeholder="Confirm new password" minLength={8} autoComplete="new-password" required />
          <button>Save</button>
        </form>}
      </div>)}
      <h2>Create account</h2>
      <form className="list" onSubmit={create}>
        <input name="username" placeholder="Username" required />
        <input name="password" type="password" placeholder="Password (8+ characters)" minLength={8} autoComplete="new-password" required />
        <input name="confirm" type="password" placeholder="Confirm password" minLength={8} autoComplete="new-password" required />
        <select name="role"><option value="user">user</option><option value="admin">admin</option></select>
        <button>Create account</button>
      </form>
    </>
  );
}
