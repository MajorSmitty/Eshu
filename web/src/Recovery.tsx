import { FormEvent, useEffect, useState } from "react";
import { copyText } from "./clipboard";

async function call(path: string, body?: object, headers: Record<string, string> = {}) {
  const res = await fetch("/api/recovery" + path, body && { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${res.status})`);
  return data;
}

function Code({ code }: { code: string }) {
  const [copied, setCopied] = useState("Copy code");
  return (
    <>
      <p>Save this recovery code somewhere safe. It is shown once.</p>
      <input className="recovery-code" readOnly value={code} aria-label="Recovery code" onFocus={(e) => e.target.select()} />
      <button type="button" onClick={() => copyText(code).then(() => setCopied("Copied"), (e) => setCopied(e.message))}>{copied}</button>
    </>
  );
}

/** Settings > Account, for admins. */
export function RecoveryCode() {
  const [set, setSet] = useState<boolean | null>(null);
  const [code, setCode] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => { call("").then((d) => setSet(d.set), () => {}); }, []);
  async function make(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    try {
      setCode((await call("/code", Object.fromEntries(new FormData(form)))).code);
      setSet(true); setStatus(""); form.reset();
    } catch (x) { setStatus((x as Error).message); }
  }
  return (
    <div className="list">
      <h3>Recovery code</h3>
      <p className="system-muted">
        {set ? "You have a recovery code. Making a new one cancels the old one." : set === false ? "You don't have one yet. Without it, a forgotten admin password can't be reset." : ""}
      </p>
      {code && <Code key={code} code={code} />}
      <form className="list" onSubmit={make}>
        <input type="password" name="password" placeholder="Current password" autoComplete="current-password" required />
        <button>{set ? "Make a new code" : "Create recovery code"}</button>
      </form>
      <p role="status">{status}</p>
    </div>
  );
}

/** Shown from the sign-in screen, in the desktop window only. */
export function ForgotPassword({ desktop, onBack }: { desktop: any; onBack: () => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  async function reset(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const { again, ...values } = Object.fromEntries(new FormData(e.currentTarget));
    if (values.new_password !== again) { setError("The passwords don't match."); return; }
    try {
      setCode((await call("/reset", values, { "X-Eshu-Desktop": await desktop.desktop_key() })).code);
      await desktop.forget_login?.()?.catch(() => {}); // the saved password is the old one
    } catch (x) { setError((x as Error).message); }
  }
  if (code) return (
    <div className="login">
      <h1>Password changed</h1>
      <Code code={code} />
      <button className="send" onClick={onBack}>I've saved it, sign in</button>
    </div>
  );
  return (
    <form className="login" onSubmit={reset}>
      <h1>Reset admin password</h1>
      <p className="system-muted">Enter the recovery code you saved. Other users can ask their admin for a new password.</p>
      <input name="username" placeholder="Admin username" aria-label="Admin username" autoCapitalize="none" required />
      <input name="code" placeholder="Recovery code" aria-label="Recovery code" autoComplete="off" required />
      <input name="new_password" type="password" placeholder="New password (8+ characters)" aria-label="New password" autoComplete="new-password" minLength={8} required />
      <input name="again" type="password" placeholder="Confirm new password" aria-label="Confirm new password" autoComplete="new-password" minLength={8} required />
      <button className="send">Reset password</button>
      <button type="button" onClick={onBack}>Back</button>
      <p className="err">{error}</p>
    </form>
  );
}
