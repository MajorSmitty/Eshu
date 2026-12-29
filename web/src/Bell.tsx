import { useCallback, useEffect, useRef, useState } from "react";

type Item = { id: number; title: string; body: string; target: string; created_at: string; read_at?: string | null };

export async function notifications(path: string, method = "GET", body?: unknown) {
  const response = await fetch(`/api/notifications${path}`, { method, credentials: "same-origin",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  return data;
}

/** The bell in the top bar. Choosing a notification hands its target back to the app. */
export default function Bell({ onOpen, onSettings }: { onOpen: (target: string) => void; onSettings: () => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const refresh = useCallback(() => notifications("").then(
    (d) => { setItems(d.items); setUnread(d.unread); setError(""); },
    (e) => setError((e as Error).message)), []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 20000);
    return () => clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (!open) return;
    void refresh();
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", escape); };
  }, [open, refresh]);

  const act = (path: string, method: string) => notifications(path, method, method === "POST" ? {} : undefined)
    .then(refresh, (e) => setError((e as Error).message));

  function choose(item: Item) {
    if (!item.read_at) void act(`/${item.id}/read`, "POST");
    if (item.target) { setOpen(false); onOpen(item.target); }
  }

  return <div className="bell" ref={box}>
    <button type="button" className="bell-button" aria-expanded={open} title="Notifications"
      aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"} onClick={() => setOpen(!open)}>
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 8h-17C3.500 16 6 15 6 9Z" /><path d="M10 20.500a2.200 2.200 0 0 0 4 0" />
      </svg>
      {unread > 0 && <span className="bell-count">{unread > 99 ? "99+" : unread}</span>}
    </button>
    {open && <div className="bell-panel" role="dialog" aria-label="Notifications">
      <div className="bell-head">
        <b>Notifications</b>
        <button type="button" disabled={!unread} onClick={() => void act("/read-all", "POST")}>Mark all read</button>
        <button type="button" disabled={!items.length} onClick={() => { if (confirm("Clear all notifications?")) void act("", "DELETE"); }}>Clear all</button>
      </div>
      {error && <p className="bell-empty" role="alert">{error}</p>}
      <div className="bell-list">
        {items.map((item) => <button type="button" className={"bell-item" + (item.read_at ? "" : " unread")} key={item.id} onClick={() => choose(item)}>
          <strong>{item.title}</strong>
          {item.body && <span>{item.body}</span>}
          <small>{new Date(item.created_at.replace(" ", "T") + "Z").toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</small>
        </button>)}
        {!items.length && !error && <p className="bell-empty">Nothing new.</p>}
      </div>
      <button type="button" className="bell-foot" onClick={() => { setOpen(false); onSettings(); }}>Choose what you hear about</button>
    </div>}
  </div>;
}
