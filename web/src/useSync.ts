import { useEffect, useRef, useState } from "react";

type Now = { chat?: number; busy: boolean; idle: boolean };  // idle: nothing typed that a reload would lose
type Changes = {
  onList: () => void;  // chats or projects changed on another device
  onChat: (id: number) => void;  // the open chat has new messages from another device
  onGone: (id: number) => void;  // the open chat was deleted on another device
  onBack: () => void;  // the connection is back
  onEnded: () => void;  // signed out or unlinked
};

/** Asks Eshu every few seconds what changed elsewhere. Returns whether it can be reached. */
export function useSync(now: Now, changes: Changes) {
  const [link, setLink] = useState<"on" | "lost" | "back">("on");
  const live = useRef({ now, changes });
  live.current = { now, changes };
  // The newest message this window already shows. Empty means: accept whatever Eshu says next.
  const seen = useRef<{ chat: number; last: number } | null>(null);
  if (now.busy) seen.current = null;  // its own reply is on screen already

  useEffect(() => {
    let timer = 0, over = false, asking = false, fails = 0, stamp = "", version = "";
    async function ask() {
      if (asking || over) return;
      clearTimeout(timer);
      asking = true;
      const before = live.current.now;
      try {
        const res = await fetch(`/api/sync?chat=${before.chat ?? 0}`, { signal: AbortSignal.timeout(8000) });
        if (over) return;
        if (res.status === 401) { over = true; live.current.changes.onEnded(); return; }
        if (!res.ok) throw new Error();
        const found = await res.json();
        const { now, changes } = live.current;
        if (fails >= 2) {
          setLink("back");
          window.setTimeout(() => setLink((l) => l === "back" ? "on" : l), 5000);
          changes.onBack();
        }
        fails = 0;
        version ||= found.version;
        // Eshu was updated: these screens belong to the old version.
        if (version !== found.version && now.idle && !now.busy) { window.location.reload(); return; }
        if (!now.busy && !before.busy) {
          if (stamp && stamp !== found.stamp) changes.onList();
          stamp = found.stamp;
          if (now.chat && now.chat === before.chat) {
            if (found.last === null) changes.onGone(now.chat);
            else {
              if (seen.current?.chat === now.chat && seen.current.last !== found.last) changes.onChat(now.chat);
              seen.current = { chat: now.chat, last: found.last };
            }
          }
        }
      } catch {
        if (!over && ++fails === 2) setLink("lost");
      } finally {
        asking = false;
        if (!over) timer = window.setTimeout(ask, fails ? 3000 : document.hidden ? 20000 : 5000);
      }
    }
    const wake = () => { if (!document.hidden) void ask(); };
    void ask();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("eshu-check", ask);  // a request just failed, so find out why now
    return () => {
      over = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("eshu-check", ask);
    };
  }, []);

  return { link, seen };
}
