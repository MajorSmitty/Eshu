import { copyText } from "./clipboard";
import { ActivityLog, RestoreMine, Snapshots } from "./Backups";
import LocalModels from "./LocalModels";
import Mic from "./Mic";
import Speak from "./Speak";
import KokoroSettings from "./KokoroSettings";
import type { TtsPreferences } from "./KokoroSettings";
import Danger from "./Danger";
import Help from "./Help";
import { ForgotPassword, RecoveryCode } from "./Recovery";
import { FormEvent, useEffect, useRef, useState, DragEvent } from "react";
import Extras, { Account, EXTRAS, Project } from "./Extras";
import { Attached, Attachment, readAttachment } from "./attach";
import type { UploadLimits } from "./attach";
import Accounts from "./Accounts";
import Discord from "./Discord";
import Projects from "./Projects";
import MemorySettings from "./MemorySettings";
import FilesSettings from "./FilesSettings";
import Copilot from "./Copilot";
import Icon from "./Icon";
import SettingsNav from "./SettingsNav";
import FileReply, { EarlierFiles } from "./FileReply";
import PhoneAccess from "./PhoneAccess";
import Link, { arrival, LinkBrowser } from "./Link";
import Automations from "./Automations";
import RepositoryAnalysis from "./RepositoryAnalysis";
import About from "./About";
import UniversalSearch from "./UniversalSearch";
import SystemCenter from "./SystemCenter";
import NotificationCenter from "./NotificationCenter";
import Bell from "./Bell";
import ModelPicker from "./ModelPicker";
import ThisComputer from "./ThisComputer";
import Resizer from "./Resizer";
import Prompts, { Mode } from "./Prompts";
import logo from "./eshu.png";
import Humanizer, { withoutOptions } from "./Humanizer";
import { useSync } from "./useSync";
import { ReplyInfo, ReplyText, splitSources, type ReplyNotes } from "./Reply";

type Pane = "research" | "journal" | "general" | "humanize" | "debug";
type KnowledgeSource = NonNullable<ReplyNotes["knowledge_sources"]>[number];
type Msg = { id?: number; role: string; content: string; model?: string | null; attachments?: Attachment[] | string | null; speakId?: string; knowledge_sources?: KnowledgeSource[]; meta?: ReplyNotes; meta_json?: string };
type User = { username: string; role: string };
type Chat = { id: number; title: string; created_at?: string; project_id?: number | null; repository_id?: number | null; mode?: Pane | null; archived?: number };
type RepositorySummary = { id: number; name: string; file_count: number; indexed_files?: number; project_id?: number | null };

const NAV = ["Chat", "Research", "Journal", "Humanizer", "Code Copilot", "Repository Analysis", "Prompts", "Automations", "Local Models", ...EXTRAS, "Settings"];
const SETTINGS_TABS = ["General", "Text-to-Speech", "Discord", "Local Models", "Projects", "Brain", "Memory", "Import", "Skills", "Notifications"];
const TOOL_PAGES = NAV.slice(5).filter((n) => !SETTINGS_TABS.includes(n) && n !== "Settings");  // Settings has its own button at the top
const PRESETS: [string, Pane, string][] = [
  ["Conversational rewrite", "humanize", "Rewrite this in a natural, conversational voice:\n\n"],
  ["Storyteller", "humanize", "Rewrite this as a short narrative:\n\n"],
  ["Refactor", "debug", "Refactor this code and explain the changes:\n\n"],
  ["Find the bug", "debug", "Find and fix the bug in this code:\n\n"],
];
const PROMPTS: [string, Pane, string][] = [
  ["Draft a reply", "humanize", "Draft a reply to this message. Ask me if something is missing:\n\n"],
  ["Draft a report", "humanize", "Write a first draft of a report from these notes:\n\n"],
  ["Summarize", "humanize", "Summarize into key points, decisions and action items:\n\n"],
  ["Tighten an email", "humanize", "Make this email shorter and warmer:\n\n"],
  ["Explain code", "debug", "Explain what this code does, step by step:\n\n"],
  ["Write tests", "debug", "Write unit tests for this code:\n\n"],
];

async function api(path: string, body?: unknown, signal?: AbortSignal) {
  const res = await fetch("/api" + path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
  }).catch((x) => {
    if (x.name !== "TypeError") throw x;  // Stop was pressed
    window.dispatchEvent(new Event("eshu-check"));
    throw new Error("Can't reach the main PC right now. Check that it's on and that Eshu is running there.");
  });
  if (!res.ok) {
    const d = await res.json().catch(() => null);
    if (res.status === 401 && path !== "/auth/login") window.dispatchEvent(new Event("eshu-check"));
    if (!d && [502, 503, 504].includes(res.status)) {
      window.dispatchEvent(new Event("eshu-check"));
      throw new Error("Can't reach the main PC right now. Check that it's on and that Eshu is running there.");
    }
    throw new Error(typeof d?.detail === "string" ? d.detail : `Request failed (${res.status})`);
  }
  return res;
}
const get = async (path: string) => (await api(path)).json();
function replyNotes(message: Msg): ReplyNotes {
  let stored: ReplyNotes = {};
  if (message.meta_json) {
    try { stored = JSON.parse(message.meta_json); } catch { /* older rows may hold nothing useful */ }
  }
  return { ...stored, ...message.meta, knowledge_sources: message.knowledge_sources ?? stored.knowledge_sources };
}

export default function App() {
  const [user, setUser] = useState<User | null>();
  const [ended, setEnded] = useState(false);
  const [linkCode, setLinkCode] = useState(arrival?.kind === "link" ? arrival.value : "");
  const whoami = () => get("/auth/me").then(setUser, () => setUser(null));
  useEffect(() => {
    // A Portal opens Eshu with a ticket that signs it in.
    if (arrival?.kind === "enter") api("/link/enter", { ticket: arrival.value }).then(whoami, whoami);
    else whoami();
  }, []);
  if (user === undefined) return null;
  if (linkCode) return <LinkBrowser code={linkCode} onSkip={() => setLinkCode("")} onLinked={() => whoami().then(() => setLinkCode(""))} />;
  return user ? <Workspace user={user} onLogout={() => { setEnded(false); setUser(null); }} onEnded={() => {
    // A Portal signs itself back in, or shows how to link again. Its first screen handles both.
    const portal = (window as any).pywebview?.api?.reconnect;
    if (portal) portal(); else { setEnded(true); setUser(null); }
  }} /> : <Login onLogin={setUser} ended={ended} />;
}

// A touch keyboard has no Shift+Enter, so Enter starts a new line there and the button sends.
const touch = window.matchMedia("(pointer: coarse)").matches;

function Login({ onLogin, ended }: { onLogin: (u: User) => void; ended: boolean }) {
  const [error, setError] = useState("");
  // Only the desktop window has this bridge; phones and browsers don't.
  const [desktop, setDesktop] = useState((window as any).pywebview?.api);
  const [remember, setRemember] = useState(false);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [forgot, setForgot] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const ready = () => setDesktop((window as any).pywebview?.api);
    window.addEventListener("pywebviewready", ready);
    ready();
    return () => window.removeEventListener("pywebviewready", ready);
  }, []);
  useEffect(() => {
    desktop?.saved_login?.().then((saved: { username: string; password: string } | null) => {
      const fields = form.current?.elements as any;
      if (!saved || !fields || fields.username.value || fields.password.value) return;
      fields.username.value = saved.username;
      fields.password.value = saved.password;
      setRemember(true);
    }, () => {});
  }, [desktop]);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const values = { username: String(data.get("username")), password: String(data.get("password")) };
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", { ...values, remember: data.get("keep") === "on" });
      // A failure to save must not block logging in
      await (remember ? desktop?.remember_login?.(values.username, values.password) : desktop?.forget_login?.())?.catch(() => {});
      onLogin(await get("/auth/me"));
    } catch (x) { setError((x as Error).message); }
    finally { setBusy(false); }
  }
  if (forgot) return <ForgotPassword desktop={desktop} onBack={() => setForgot(false)} />;
  return (
    <form className="login" onSubmit={submit} ref={form}>
      <img src={logo} alt="" /><h1>Eshu</h1>
      {ended && <p role="status">You were signed out of this device. Sign in again to continue.</p>}
      <input name="username" placeholder="Username" aria-label="Username" autoComplete="username" autoCapitalize="none" autoCorrect="off" required />
      <div className="login-password">
        <input name="password" type={show ? "text" : "password"} placeholder="Password" aria-label="Password" autoComplete="current-password" autoCapitalize="none" required />
        <button type="button" aria-pressed={show} onClick={() => setShow(!show)}>{show ? "Hide" : "Show"}</button>
      </div>
      {!desktop?.remember_login && <label><input type="checkbox" name="keep" /> Keep me signed in for 30 days</label>}
      {desktop?.remember_login && <label><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember me on this computer</label>}
      <button className="send" disabled={busy}>{busy ? "Signing in…" : "Log in"}</button>
      {desktop?.desktop_key && <button type="button" onClick={() => setForgot(true)}>Forgot password?</button>}
      {desktop?.reconnect && <button type="button" onClick={() => desktop.reconnect()}>Sign back in with this Portal</button>}
      <p className="err">{error}</p>
    </form>
  );
}

function Workspace({ user, onLogout, onEnded }: { user: User; onLogout: () => void; onEnded: () => void }) {
  const [nav, setNav] = useState(NAV[0]);
  const [projectMode, setProjectMode] = useState(false);
  const [projectOpened, setProjectOpened] = useState(false);
  const [tab, setTab] = useState(SETTINGS_TABS[0]);
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState("");
  const [showAuto, setShowAuto] = useState(false);
  const [ttsPreferences, setTtsPreferences] = useState<TtsPreferences>({ voice: "af_heart", speed: 1, auto_speak: false });
  useEffect(() => {
    const open = (event: Event) => { setTab((event as CustomEvent<string>).detail); setNav("Settings"); };
    window.addEventListener("eshu-settings", open);
    return () => window.removeEventListener("eshu-settings", open);
  }, []);
  const [autoSpeakId, setAutoSpeakId] = useState("");
  const [chats, setChats] = useState<Chat[]>([]);
  const [ids, setIds] = useState<Partial<Record<Pane, number>>>({});
  const [msgs, setMsgs] = useState<Record<Pane, Msg[]>>({ research: [], journal: [], general: [], humanize: [], debug: [] });
  const [pane, setPane] = useState<Pane>("general");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController>();
  const [tools, setTools] = useState(false);
  const [effort, setEffort] = useState("low");
  const [notice, setNotice] = useState("");
  const [menu, setMenu] = useState(false);
  const [asks, setAsks] = useState<{ id: number; action: string; args: Record<string, string> }[]>([]);
  useEffect(() => {
    if (busy) return;
    const load = () => get("/pending").then(setAsks, () => {});
    load();
    const later = [8000, 30000, 90000].map((ms) => setTimeout(load, ms));  // memory suggestions arrive after the reply
    return () => later.forEach(clearTimeout);
  }, [busy, nav]);
  // Load preferences immediately so automatic speech works without visiting Settings first.
  useEffect(() => {
    let live = true;
    get("/tts/preferences").then((prefs) => { if (live) setTtsPreferences(prefs); }, fail);
    return () => { live = false; };
  }, []);
  // Refresh on opening the TTS tab so a voice changed with Discord `/voice` is reflected.
  useEffect(() => {
    if (nav !== "Settings" || tab !== "Text-to-Speech") return;
    let live = true;
    get("/tts/preferences").then((prefs) => { if (live) setTtsPreferences(prefs); }, fail);
    return () => { live = false; };
  }, [nav, tab]);
  async function saveTtsPreferences(next: TtsPreferences) {
    const response = await api("/tts/preferences", next);
    const saved = await response.json();
    setTtsPreferences(saved);
  }
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const box = useRef<HTMLTextAreaElement>(null);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<{ id: number; title: string; snippet: string }[]>([]);
  useEffect(() => {
    let live = true;
    if (query.trim().length < 2) { setHits([]); return; }
    get(`/search?q=${encodeURIComponent(query)}`).then((d) => { if (live) setHits(d); }, () => {});
    return () => { live = false; };
  }, [query]);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Partial<Record<Pane, number>>>({});
  const [repositories, setRepositories] = useState<RepositorySummary[]>([]);
  const [repositoryContextId, setRepositoryContextId] = useState<number | null>(null);
  const reload = () => { get("/chats").then(setChats, fail); get("/projects").then(setProjects, fail); get("/repositories").then(setRepositories, () => {}); };
  const [files, setFiles] = useState<Attachment[]>([]);
  const [source, setSource] = useState("");  // the Humanizer's left-hand box
  const [away, setAway] = useState(false);  // scrolled up from the newest message
  const [dropping, setDropping] = useState(false);
  const [attachmentStatus, setAttachmentStatus] = useState("");
  const [uploadLimits, setUploadLimits] = useState<UploadLimits>({ code_zip_mb: 250, document_mb: 100, image_mb: 25, max_chat_attachments: 8, max_chat_images: 4, max_chat_zips: 2 });
  const [incognito, setIncognito] = useState(false);
  const foldKey = `eshu-collapsed-${user.username}`;
  const journalFoldKey = `eshu-journal-collapsed-${user.username}`;
  const [journalCollapsed, setJournalCollapsed] = useState<boolean>(() => {
    try { return localStorage.getItem(journalFoldKey) === "true"; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem(journalFoldKey, String(journalCollapsed)); } catch { /* storage is off */ }
  }, [journalCollapsed, journalFoldKey]);
  const [folded, setFolded] = useState<number[]>(() => {
    try { return JSON.parse(localStorage.getItem(foldKey) ?? "[]"); } catch { return []; }
  });
  useEffect(() => { try { localStorage.setItem(foldKey, JSON.stringify(folded)); } catch { /* storage is off */ } }, [folded]);
  const [naming, setNaming] = useState(false);
  const [moving, setMoving] = useState<number>();
  const [dropTarget, setDropTarget] = useState<number>();
  const fold = (id: number) => setFolded((s) => s.includes(id) ? s.filter((x) => x !== id) : [...s, id]);
  async function attach(list: File[]) {
    setError("");
    const all = [...files, ...list.map((file) => ({ name: file.name, kind: file.type.startsWith("image/") || /\.(png|jpe?g|webp)$/i.test(file.name) ? "image" : "text", data: "" }))];
    const images = all.filter((item) => item.kind === "image").length;
    const zips = all.filter((item) => item.kind === "text" && item.name.toLowerCase().endsWith(".zip")).length;
    if (all.length > uploadLimits.max_chat_attachments) { setError(`Attach no more than ${uploadLimits.max_chat_attachments} files to one message.`); return; }
    if (images > uploadLimits.max_chat_images) { setError(`Attach no more than ${uploadLimits.max_chat_images} images to one message.`); return; }
    if (zips > uploadLimits.max_chat_zips) { setError(`Attach no more than ${uploadLimits.max_chat_zips} code ZIPs to one message.`); return; }
    for (const file of list) {
      try {
        setAttachmentStatus(`Preparing ${file.name}…`);
        const added = await readAttachment(file, (percent) => setAttachmentStatus(`Uploading ${file.name} · ${percent}%`), uploadLimits);
        setFiles((current) => [...current, added]);
        setAttachmentStatus(`Added ${file.name}`);
      } catch (x) { fail(x); break; }
    }
    window.setTimeout(() => setAttachmentStatus(""), 3500);
  }
  const parsed = (m: Msg): Attachment[] => typeof m.attachments === "string" ? JSON.parse(m.attachments) : m.attachments ?? [];
  const fail = (x: unknown) => setError((x as Error).message);
  // The chosen model is kept with the account, so it survives restarts and follows you to your phone
  const refreshModels = (report?: boolean) => get("/models").then((d) => {
    setModels(d.models ?? []); setModel(d.selected ?? ""); setError((e) => /Ollama unreachable/i.test(e) ? "" : e);
  }, report === true ? fail : () => {});
  const chooseModel = (name: string) => { setModel(name); api("/models/choice", { name }).catch(fail); };
  useEffect(() => {
    refreshModels(true);
    get("/upload-limits").then(setUploadLimits, () => {});
    reload();
  }, []);

  const latest = useRef({ ids, busy });
  latest.current = { ids, busy };
  const { link, seen } = useSync({ chat: incognito ? undefined : ids[pane], busy, idle: !text && !source && !files.length && !msgs[pane].length }, {
    onList: reload,
    onChat: (id) => { get(`/chats/${id}/messages`).then((list: Msg[]) => {
      const { ids, busy } = latest.current;  // something else may be open by now
      const to = (Object.keys(ids) as Pane[]).find((p) => ids[p] === id);
      if (to && !busy) setMsgs((m) => ({ ...m, [to]: list }));
    }, () => {}); },
    onGone: (id) => {
      const to = (Object.keys(ids) as Pane[]).find((p) => ids[p] === id);
      if (!to) return;
      setIds((s) => ({ ...s, [to]: undefined })); setMsgs((s) => ({ ...s, [to]: [] }));
      window.setTimeout(() => setNotice("That chat was deleted on another device."), 50);  // closing the chat clears notices
    },
    onBack: () => { setError(""); reload(); refreshModels(); },
    onEnded,
  });

  // Follow the reply only while the reader is already at the bottom.
  useEffect(() => { follow.current = true; }, [nav, ids[pane]]);
  useEffect(() => {
    const el = scroller.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  }, [msgs, status, nav, pane]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight + 2, 200)}px`;
  }, [text, nav]);
  useEffect(() => { setMenu(false); setNotice(""); }, [nav, ids[pane]]);
  useEffect(() => {
    if (!menu) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenu(false);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [menu]);

  async function send(to: Pane, content: string, attachments: Attachment[] = [], base = msgs[to], once = "") {
    const picked = once || model;  // "once" is a retry with another model
    if (attachments.length && !content.trim()) content = "Please look at the attachment.";
    if (!content.trim() || busy) return;
    if (attachments.length) setFiles([]);
    setAttachmentStatus("");
    setBusy(true); setError(""); setNotice(""); setText(""); follow.current = true;
    const start = performance.now();
    let reply = "", used = "", why = "";
    let knowledgeSources: KnowledgeSource[] = [];
    let meta: ReplyNotes | undefined;
    let completed = false;
    const speakId = `reply-${to}-${Date.now()}-${Math.floor(performance.now())}`;
    const history = [...base, { role: "user", content, attachments }];
    try {
      let id = ids[to];
      if (!incognito && !id) {
        const chat: Chat = await (await api("/chats", { title: to === "journal" ? `Journal, ${new Date().toLocaleDateString()}` : withoutOptions(content).slice(0, 40), project_id: project[to] ?? null, repository_id: to === "debug" ? repositoryContextId : null })).json();
        id = chat.id;
        setIds((s) => ({ ...s, [to]: chat.id }));
        setChats((s) => [{ ...chat, mode: to }, ...s]);
        setFolded((s) => s.filter((x) => x !== chat.project_id));
      }
      const paint = () => setMsgs((s) => ({ ...s, [to]: [...history, { role: "assistant", content: reply, model: used, speakId, knowledge_sources: knowledgeSources, meta: { ...meta, why } }] }));
      paint();
      const signal = (abort.current = new AbortController()).signal;
      const res = incognito
        ? await api("/incognito/stream", { messages: history.filter((m) => m.content).map((m) => ({ role: m.role, content: m.content, attachments: parsed(m) })), model: picked || null, mode: to, effort }, signal)
        : await api(`/chats/${id}/stream`, { content, model: picked || null, mode: to, attachments, tools, effort, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, repository_id: to === "debug" ? repositoryContextId : null }, signal);
      const reader = res.body!.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop()!;
        for (const ev of events) {
          if (!ev.startsWith("data: ") || ev === "data: [DONE]") continue;
          const data = JSON.parse(ev.slice(6));
          if (data.error) setError(data.error);
          used = data.model ?? used;
          why = data.why ?? why;
          if (Array.isArray(data.knowledge_sources)) knowledgeSources = data.knowledge_sources;
          if (data.meta) meta = data.meta;
          if (data.trimmed) setNotice(`This chat is long, so the oldest ${data.trimmed} messages were left out of this reply.`);
          if (data.status) setStatus(data.status);
          if (data.delta) setStatus("");
          reply += data.delta ?? "";
        }
        paint();
      }
      completed = true;
    } catch (x) {
      if ((x as Error).name !== "AbortError") {
        fail(x); if (to !== "humanize") setText(content); setFiles(attachments);
        // Nothing is stored server side, so drop the failed turn before a retry.
        if (incognito && !reply) setMsgs((s) => ({ ...s, [to]: base }));
      }
    }
    if (completed && ttsPreferences.auto_speak && reply.trim()) {
      if (reply.length <= 6000) setAutoSpeakId(speakId);
      else setNotice("Automatic speech skipped because this response exceeds 6,000 characters. Use the Speak controls for shorter sections.");
    }
    setStatus(""); setBusy(false);
  }

  async function redo(editing: boolean, once = "") {
    const id = ids[pane], at = msgs[pane].map((m) => m.role).lastIndexOf("user");
    if (busy || at < 0 || (!incognito && !id)) return;
    try {
      const q = incognito
        ? { content: msgs[pane][at].content, attachments: parsed(msgs[pane][at]) }
        : await (await api(`/chats/${id}/rewind`, {})).json();
      const base = msgs[pane].slice(0, at);
      setMsgs((s) => ({ ...s, [pane]: base }));
      if (editing) { setText(q.content); setFiles(q.attachments); }
      else await send(pane, q.content, q.attachments, base, once);
    } catch (x) { fail(x); }
  }

  // Entering or leaving incognito empties every screen, so nothing crosses over.
  function switchIncognito(on: boolean) {
    setIncognito(on);
    setIds({}); setProject({}); setRepositoryContextId(null);
    setMsgs({ research: [], journal: [], general: [], humanize: [], debug: [] });
    setText(""); setSource(""); setFiles([]); setError(""); setNotice("");
  }

  async function openChat(id: number) {
    try {
      const list: Msg[] = await get(`/chats/${id}/messages`);
      if (incognito) switchIncognito(false);
      const chat = chats.find((c) => c.id === id);
      const to: Pane = chat?.mode || "general";
      setPane(to);
      setNav(to === "research" ? "Research" : to === "journal" ? "Journal" : to === "general" ? "Chat" : to === "humanize" ? "Humanizer" : "Code Copilot");
      setProjectMode(false);
      setIds((s) => ({ ...s, [to]: id }));
      setMsgs((s) => ({ ...s, [to]: list }));
      seen.current = { chat: id, last: list[list.length - 1]?.id ?? 0 };
      if (to === "humanize") {
        const first = [...list].reverse().find((m) => m.role === "user" && !/^Revise (your last rewrite|this version)/.test(m.content));
        setSource(first ? withoutOptions(first.content) : "");
      }
      setProject((s) => ({ ...s, [to]: chat?.project_id ?? undefined }));
      setRepositoryContextId(to === "debug" ? chat?.repository_id ?? null : null);
    } catch (x) { fail(x); }
  }

  // An empty chat, outside any project unless one is given. Incognito stays incognito.
  function newChat(projectId?: number) {
    const to: Pane = work && !(projectId && pane === "journal") ? pane : "general";
    if (projectId && incognito) switchIncognito(false);
    if (!work || to !== pane) { setNav("Chat"); setPane(to); }
    setIds((s) => ({ ...s, [to]: undefined }));
    setMsgs((s) => ({ ...s, [to]: [] }));
    setProject((s) => ({ ...s, [to]: projectId }));
    if (to === "debug") setRepositoryContextId(null);
    if (to === "humanize") setSource("");
    if (projectId) setFolded((s) => s.filter((x) => x !== projectId));
  }


  function changeRepositoryContext(value: string) {
    const next = value ? Number(value) : null;
    if (next === repositoryContextId) return;
    // Switching a repository starts a fresh chat so previous non-repository or
    // different-repository messages cannot leak into the new source context.
    if (ids.debug) {
      setIds((s) => ({ ...s, debug: undefined }));
      setMsgs((s) => ({ ...s, debug: [] }));
    }
    setRepositoryContextId(next);
    const associatedProject = repositories.find((repo) => repo.id === next)?.project_id ?? undefined;
    setProject((current) => ({ ...current, debug: associatedProject }));
    setNotice(next ? "A new Code Copilot conversation will use the selected repository as its source of truth." : "Repository context removed. A new Code Copilot conversation will use normal knowledge settings.");
  }

  async function useRepositoryInCopilot(repositoryId: number, projectId?: number | null) {
    // Refresh the parent selector after a repository was created from the
    // Repository Analysis page; otherwise Code Copilot can hold a valid id that
    // is not yet present in its dropdown/banner state.
    try { setRepositories(await get("/repositories")); } catch { /* the chat request still validates ownership */ }
    // Start a fresh code-focused conversation so repository analysis can't inherit
    // unrelated chat history from a previous Code Copilot session.
    setRepositoryContextId(repositoryId);
    setProject((s) => ({ ...s, debug: projectId ?? undefined }));
    setIds((s) => ({ ...s, debug: undefined }));
    setMsgs((s) => ({ ...s, debug: [] }));
    setPane("debug");
    setProjectMode(false);  // repository questions live in the Chat tab
    setNav("Code Copilot");
    setText("Analyze this repository. Map its architecture and cite exact files and line ranges. ");
  }

  async function moveChat(value: string) {
    const to = value ? +value : undefined, id = ids[pane];
    try {
      if (id) await api(`/chats/${id}/project`, { project_id: to ?? null });
      setProject((s) => ({ ...s, [pane]: to }));
      reload();
    } catch (x) { fail(x); }
  }

  async function addProject(name: string) {
    setNaming(false);
    if (!name.trim()) return;
    try {
      await api("/projects", { name: name.trim() });
      reload();
    } catch (x) { fail(x); }
  }

  // Files a chat under a project, or takes it out of one
  async function fileChat(id: number, to?: number) {
    setMoving(undefined); setDropTarget(undefined);
    if ((chats.find((c) => c.id === id)?.project_id ?? undefined) === to) return;
    try {
      await api(`/chats/${id}/project`, { project_id: to ?? null });
      (Object.keys(ids) as Pane[]).filter((p) => ids[p] === id).forEach((p) => setProject((s) => ({ ...s, [p]: to })));
      if (to) setFolded((s) => s.filter((x) => x !== to));
      reload();
    } catch (x) { fail(x); }
  }
  // Props for anywhere a chat can be dropped. 0 stands for "no project".
  const dropZone = (target: number) => ({
    onDragOver: (e: DragEvent) => { if (e.dataTransfer.types.includes("text/eshu-chat")) { e.preventDefault(); setDropTarget(target); } },
    onDragLeave: (e: DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDropTarget(undefined); },
    onDrop: (e: DragEvent) => {
      const id = Number(e.dataTransfer.getData("text/eshu-chat"));
      if (id) { e.preventDefault(); fileChat(id, target || undefined); }
    },
  });

  async function rename(table: "chats" | "projects", id: number, current = "") {
    const name = prompt("Rename to", current)?.trim();
    if (!name) return;
    try { await api(`/${table}/${id}/rename`, { name }); reload(); }
    catch (x) { fail(x); }
  }

  async function remove(table: "chats" | "projects", id: number, name: string) {
    const warning = table === "chats" ? "This cannot be undone." : "Its documents are deleted. Its chats are kept.";
    if (!confirm(`Delete "${name}"? ${warning}`)) return;
    try {
      await api(`/${table}/${id}/delete`, {});
      if (table === "chats") {
        (["research", "journal", "general", "humanize", "debug"] as Pane[]).filter((p) => ids[p] === id).forEach((p) => {
          setIds((s) => ({ ...s, [p]: undefined }));
          setMsgs((s) => ({ ...s, [p]: [] }));
        });
      } else {
        setProject((s) => ({
          research: s.research === id ? undefined : s.research,
          journal: s.journal === id ? undefined : s.journal,
          general: s.general === id ? undefined : s.general,
          humanize: s.humanize === id ? undefined : s.humanize,
          debug: s.debug === id ? undefined : s.debug,
        }));
      }
      reload();
    } catch (x) { fail(x); }
  }

  async function archive(id: number, archived: boolean) {
    try {
      await api(`/chats/${id}/archive`, { archived });
      if (archived) (Object.keys(ids) as Pane[]).filter((p) => ids[p] === id).forEach((p) => {
        setIds((s) => ({ ...s, [p]: undefined }));
        setMsgs((s) => ({ ...s, [p]: [] }));
      });
      reload();
    } catch (x) { fail(x); }
  }
  const active = chats.filter((c) => !c.archived);
  const liveProjects = projects.filter((p) => !p.archived);
  const shelved = projects.filter((p) => p.archived);
  async function archiveProject(id: number, archived: boolean) {
    try {
      await api(`/projects/${id}/archive`, { archived });
      if (archived) setProject((s) => Object.fromEntries(Object.entries(s).filter(([, v]) => v !== id)));
      reload();
    } catch (x) { fail(x); }
  }

  const row = (table: "chats" | "projects", id: number, name: string) => {
    const chat = table === "chats" ? chats.find((c) => c.id === id) : undefined;
    const done = table === "chats" ? !!chat?.archived : !!projects.find((p) => p.id === id)?.archived;
    const movable = !!chat && !done && chat.mode !== "journal";
    return (
      <div key={table + id}>
        <div className={"item" + (table === "chats" && ids[pane] === id ? " on" : "")} draggable={movable && !busy}
          onDragStart={(e) => e.dataTransfer.setData("text/eshu-chat", String(id))} onDragEnd={() => setDropTarget(undefined)}>
          {table === "chats"
            ? <button className="title" disabled={busy} onClick={() => openChat(id)}>{name}</button>
            : <button className="title" data-keep aria-expanded={!folded.includes(id)} title={folded.includes(id) ? "Show chats" : "Hide chats"}
                onClick={(e) => { e.stopPropagation(); fold(id); }}>{folded.includes(id) ? "▸" : "▾"} 📁 {name}</button>}
          {table === "projects" && !done && <button disabled={busy} title="New chat in this project" aria-label={`New chat in ${name}`} onClick={() => newChat(id)}><Icon name="plus" /></button>}
          {movable && liveProjects.length > 0 && <button data-keep disabled={busy} title="Move to project" aria-label={`Move ${name} to a project`}
            aria-expanded={moving === id} onClick={() => setMoving(moving === id ? undefined : id)}><Icon name="move" /></button>}
          <button disabled={busy} title="Rename" aria-label={`Rename ${name}`} onClick={() => rename(table, id, name)}>✎</button>
          <button disabled={busy} title={done ? "Unarchive" : "Archive"} aria-label={`${done ? "Unarchive" : "Archive"} ${name}`}
            onClick={() => table === "chats" ? archive(id, !done) : archiveProject(id, !done)}>{done ? "⤴" : "🗄"}</button>
          <button disabled={busy} title="Delete" aria-label={`Delete ${name}`} onClick={() => remove(table, id, name)}>🗑</button>
        </div>
        {movable && moving === id && <select className="move-to" autoFocus value={chat.project_id ?? ""} aria-label={`Project for ${name}`}
          onChange={(e) => fileChat(id, Number(e.target.value) || undefined)} onKeyDown={(e) => e.key === "Escape" && setMoving(undefined)}>
          <option value="">No project</option>
          {liveProjects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>}
      </div>
    );
  };

  const journalEntries = chats.filter((c) => c.mode === "journal" && !c.archived);
  // Stored times are UTC.
  const day = (c: Chat) => c.created_at ? new Date(c.created_at.replace(" ", "T") + "Z").toDateString() : "";

  function go(item: string) {
    setNav(item);
    if (item === "Chat") setPane("general");
    if (item === "Research") setPane("research");
    if (item === "Journal") {
      setPane("journal");
      // Carry on with today's entry rather than starting another with the same date.
      const today = journalEntries.find((c) => day(c) === new Date().toDateString());
      if (today && !ids.journal && !incognito && !busy) openChat(today.id);
    }
    if (item === "Humanizer") setPane("humanize");
    if (item === "Code Copilot") setPane("debug");
  }

  // Notification targets look like "/?view=automations" or "/?settings=backups".
  function openTarget(target: string) {
    const query = new URLSearchParams(target.split("?")[1] ?? "");
    const settings = query.get("settings");
    const wanted = ({ backups: "Backups", discord: "Discord", about: "About", link: "Link", "system-center": "System Center" } as Record<string, string>)[settings ?? ""];
    if (wanted) { setTab(wanted); setNav("Settings"); }
    else if (query.get("view") === "automations") setNav("Automations");
    else if (query.get("view") === "approvals") go("Chat");
    else if (query.get("view") === "calendar") setNav("Calendar");
  }

  const last = (p: Pane, role: string) => [...msgs[p]].reverse().find((m) => m.role === role)?.content;
  const answer = last("debug", "assistant") ?? "";
  const tag = (name?: string | null, why?: string) => name ? <div className="used">{name}{why ? ` · ${why}` : ""}</div> : null;
  const lastWhy = (p: Pane) => { const reply = [...msgs[p]].reverse().find((m) => m.role === "assistant"); return reply && replyNotes(reply).why; };
  const lastModel = (p: Pane) => [...msgs[p]].reverse().find((m) => m.role === "assistant")?.model;
  const show = (p: Pane) => nav === (p === "humanize" ? "Humanizer" : "Code Copilot");
  const folderMode = projectMode && nav === "Code Copilot" && user.role === "admin" && !incognito;
  const split = show("humanize") || (show("debug") && !folderMode);
  const thread = nav === "Chat" || nav === "Journal" || nav === "Research";
  const work = split || thread;
  const writingDesk = nav === "Humanizer";
  const activeRepository = repositories.find((repo) => repo.id === repositoryContextId) ?? null;

  // A project's own model takes over from Auto, so the picker says so.
  const current = !incognito && work ? projects.find((p) => p.id === project[pane]) : undefined;
  const projectModel = !model && current?.default_model && models.includes(current.default_model)
    ? { project: current.name, model: current.default_model } : undefined;

  const mainPC = ["127.0.0.1", "localhost"].includes(window.location.hostname) && !(window as any).pywebview?.api?.portal_info ? "Eshu" : "the main PC";
  // Shared by the message box and the Humanizer.
  const options = <>
    {pane === "debug" && !incognito && repositories.length > 0 && <select value={repositoryContextId ?? ""} disabled={busy} onChange={(e) => changeRepositoryContext(e.target.value)} aria-label="Repository context">
      <option value="">No repository</option>
      {repositories.map((repo) => <option key={repo.id} value={repo.id}>{repo.name} · {repo.indexed_files ?? repo.file_count} files</option>)}
    </select>}
    {pane !== "journal" && !incognito && <select value={project[pane] ?? ""} disabled={busy} onChange={(e) => moveChat(e.target.value)} aria-label="Project for this chat">
      <option value="">No project</option>
      {liveProjects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select>}
    <select value={effort} onChange={(e) => setEffort(e.target.value)} aria-label="Reasoning effort" title="How long the model thinks before answering">
      <option value="low">Fast</option><option value="medium">Think</option><option value="high">Think hard</option>
    </select>
    {pane !== "journal" && pane !== "research" && pane !== "humanize" && !incognito && <button type="button" className={"tools-toggle" + (tools ? " on" : "")} aria-pressed={tools}
      title="Let the model look up your notes, calendar, projects and chats, run Python, and suggest changes for you to approve" onClick={() => setTools(!tools)}>{tools ? "✓ " : ""}Tools</button>}
  </>;

  return (
    <div className="app">
      <header>
        <button className="menu" aria-label="Open navigation" aria-controls="workspace-nav" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰</button>
        <b>Eshu</b>
        <span className="header-context">Local Workspace</span>
        <span className={`connection ${models.length && link !== "lost" ? "connected" : "disconnected"}`} role="status" aria-live="polite">
          <i aria-hidden="true" />{link === "lost" ? "Not connected" : models.length ? "Ollama connected" : "No models found"}
        </span>
        <Bell onOpen={openTarget} onSettings={() => { setTab("Notifications"); setNav("Settings"); }} />
      </header>
      {menu && <div className="shade" onClick={() => setMenu(false)} />}
      <nav id="workspace-nav" aria-label="Main navigation" className={menu ? "open" : ""} onClick={(e) => {
        // Any pick in the phone menu closes it, except buttons that only rearrange the list.
        if ((e.target as HTMLElement).closest("button:not([data-keep])")) setMenu(false);
      }}>
        <div className="sidebar-brand-row">
          <div className="brand"><img src={logo} alt="" /><h1>Eshu</h1></div>
          <div className="sidebar-header-actions">
            <button
              type="button"
              className="sidebar-settings"
              title="Open settings"
              aria-label="Open settings"
              onClick={() => { setTab("General"); setNav("Settings"); }}
            ><Icon name="Settings" /></button>
            <button
              type="button"
              className="sidebar-logout"
              title="Sign out of Eshu"
              onClick={() => api("/auth/logout", {}).then(onLogout, fail)}
            ><Icon name="logout" /> Log out</button>
          </div>
        </div>
        <ModelPicker value={model} onPick={chooseModel} override={projectModel}
          onConfigure={user.role === "admin" ? () => { setShowAuto(true); setTab("Local Models"); setNav("Settings"); setMenu(false); } : undefined} />
        <div className="new-row">
          <button className="send" disabled={busy} onClick={() => newChat()}><Icon name="plus" /> New chat</button>
          <button disabled={busy} className={"incognito-toggle" + (incognito ? " on" : "")} aria-pressed={incognito} aria-label="Incognito chat"
            title={incognito ? "Incognito is on. Click to leave." : "Incognito: a chat that is not saved"}
            onClick={() => { switchIncognito(!incognito); if (!work) { setNav("Chat"); setPane("general"); } }}><Icon name="incognito" /></button>
        </div>
        <div className="nav-divider" />
        {NAV.slice(0, 5).map((n) => <button key={n} className={n === nav ? "on" : ""} onClick={() => go(n)}><Icon name={n} /> {n}</button>)}
        <button className={nav === "Search" ? "on" : ""} onClick={() => go("Search")}><Icon name="Search everything" /> Search everything</button>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search chats" aria-label="Search chats" />
        <div className="history">
          {hits.map((h) => <div className="item" key={"hit" + h.id}><button className="title" disabled={busy} title={h.snippet} onClick={() => { openChat(h.id); setQuery(""); }}>{h.title}</button></div>)}
          {query.trim().length >= 2 && !hits.length && <small>No matches</small>}
          <div className="section-head">
            <small>Projects</small>
            <button data-keep disabled={busy} title="New project" aria-label="New project" onClick={() => setNaming(true)}><Icon name="plus" /></button>
          </div>
          {naming && <form className="name-project" onSubmit={(e) => { e.preventDefault(); addProject(String(new FormData(e.currentTarget).get("name"))); }}>
            <input name="name" autoFocus maxLength={100} placeholder="Project name, then Enter" aria-label="Project name"
              onBlur={(e) => !e.target.value.trim() && setNaming(false)}
              onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setNaming(false); } }} />
          </form>}
          {!liveProjects.length && !naming && <small className="hint">Group related chats with the + above.</small>}
          {liveProjects.map((p) => {
            const inside = active.filter((c) => c.project_id === p.id && c.mode !== "journal");
            return <div key={p.id} className={"drop" + (dropTarget === p.id ? " over" : "")} {...dropZone(p.id)}>
              {row("projects", p.id, p.name)}
              {!folded.includes(p.id) && <div className="nested">
                {inside.map((c) => row("chats", c.id, c.title))}
                {!inside.length && <small className="hint">Empty. Drag a chat here or press +.</small>}
              </div>}
            </div>;
          })}
          <details className="journal-history" open={!journalCollapsed} onToggle={(e) => setJournalCollapsed(!e.currentTarget.open)}>
            <summary>Journal <span className="history-count">({active.filter((c) => c.mode === "journal").length})</span></summary>
            {!journalCollapsed && active.filter((c) => c.mode === "journal").map((c) => row("chats", c.id, c.title))}
          </details>
          <div className={"drop" + (dropTarget === 0 ? " over" : "")} {...dropZone(0)}>
            <small>Chats</small>
            {active.filter((c) => !c.project_id && c.mode !== "journal").map((c) => row("chats", c.id, c.title))}
          </div>
          {(shelved.length > 0 || chats.some((c) => c.archived)) && <details>
            <summary>Archived</summary>
            {shelved.map((p) => <div key={p.id}>
              {row("projects", p.id, p.name)}
              {!folded.includes(p.id) && <div className="nested">{active.filter((c) => c.project_id === p.id).map((c) => row("chats", c.id, c.title))}</div>}
            </div>)}
            {chats.filter((c) => c.archived).map((c) => row("chats", c.id, c.title))}
          </details>}
        </div>
        <details>
          <summary>Tools</summary>
          {TOOL_PAGES.map((n) => <button key={n} className={n === nav ? "on" : ""} onClick={() => go(n)}><Icon name={n} /> {n}</button>)}
        </details>
      </nav>
      <Resizer />
      <main className={dropping ? "dropping" : ""}
        onDragOver={(e) => { if (work && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDropping(true); } }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDropping(false); }}
        onDrop={(e) => { setDropping(false); if (work && e.dataTransfer.files.length) { e.preventDefault(); attach(Array.from(e.dataTransfer.files)); } }}>
        {link === "lost" && <div className="ollama-banner" role="alert">
          <span><b>Lost connection to {mainPC}.</b> Trying again every few seconds. Check that it's on, awake and running Eshu.</span>
        </div>}
        {link === "back" && <div className="ollama-banner good" role="status"><span><b>Connected again.</b></span></div>}
        {incognito && work && <div className="incognito" role="status">
          <span><Icon name="incognito" /> <b>Incognito.</b> Not saved to your chats. Memory, notes, past chats and tools are off.{pane === "research" && " Web searches still go online."}</span>
          <button disabled={busy} onClick={() => switchIncognito(false)}>Exit</button>
        </div>}
        {nav === "Code Copilot" && user.role === "admin" && !incognito && <div className="tabs" role="tablist" aria-label="Code Copilot mode">
          <button role="tab" aria-selected={!projectMode} className={projectMode ? "" : "on"} onClick={() => setProjectMode(false)}>Chat</button>
          <button role="tab" aria-selected={projectMode} className={projectMode ? "on" : ""} onClick={() => { setProjectMode(true); setProjectOpened(true); }}>Project folder</button>
        </div>}
        {/* stays mounted so switching tabs does not lose pending changes */}
        {projectOpened && <Copilot hidden={!folderMode} projects={projects} projectId={project.debug} />}
        {nav === "Code Copilot" && !incognito && !folderMode && <div className={activeRepository ? "repo-context-banner active" : "repo-context-banner"} role="status">
          <span>{activeRepository
            ? <><b>Repository context active:</b> {activeRepository.name} · {activeRepository.indexed_files ?? activeRepository.file_count} indexed files. Answers use repository sources and exclude unrelated personal memories.</>
            : "No repository attached."}</span>
          <button type="button" onClick={() => go("Repository Analysis")}>{activeRepository ? "Manage repository" : "Add a repository"}</button>
        </div>}
        {nav === "Journal" && !incognito && journalEntries.length > 0 && <div className="journal-bar">
          <select aria-label="Past journal entries" disabled={busy} value={ids.journal ?? ""} onChange={(e) => e.target.value ? openChat(Number(e.target.value)) : newChat()}>
            <option value="">New entry</option>
            {journalEntries.map((c) => <option key={c.id} value={c.id}>{day(c) === new Date().toDateString() ? "Today" : day(c)}{c.title.startsWith("Journal, ") ? "" : ` · ${c.title}`}</option>)}
          </select>
        </div>}
        {thread && <div className="thread" ref={scroller} onScroll={(e) => {
          const el = e.currentTarget;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
          setAway(!follow.current);
        }}>
          {!msgs[pane].length && <>
            <h2>{nav === "Journal" ? "How was your day?" : nav === "Research" ? "What should I look into?" : "How can I help?"}</h2>
            {nav === "Journal" && <p className="muted">Entries stay out of your other chats and memory.</p>}
            <div className="starters">{(nav === "Journal"
              ? ["Something that went well today was ", "Something on my mind is ", "Today I felt ", "Tomorrow I want to "]
              : nav === "Research"
                ? ["Compare the best options for ", "What is the latest news about ", "Explain with sources how "]
                : ["Help me plan ", "Explain in simple terms ", "Brainstorm ideas for ", "Summarize this for me: "]
            ).map((start) => <button key={start} type="button" onClick={() => { setText(start); box.current?.focus(); }}>{start.trim().replace(/:$/, "")}…</button>)}</div>
          </>}
          {msgs[pane].map((m, i) => <div key={i} className={"card " + (m.role === "user" ? "mine" : "")}>
            {!m.content ? (busy ? status || "Thinking…" : "No reply received.")
              : m.role === "user" ? m.content : <ReplyText text={m.content} />}
            <Attached items={parsed(m)} />
            {tag(m.model, replyNotes(m).why)}
            {m.role === "assistant" && <ReplyInfo notes={replyNotes(m)} />}
            {m.role === "assistant" && m.content && <div className="message-actions">
              <Speak text={splitSources(m.content).body} voice={ttsPreferences.voice} speed={ttsPreferences.speed} playbackId={m.speakId} autoPlay={!!m.speakId && m.speakId === autoSpeakId} />
              <button className="copy" onClick={() => copyText(m.content).catch(fail)}>Copy</button>
              {!incognito && <button className="copy" onClick={(e) => {
                const button = e.currentTarget, body = splitSources(m.content).body;
                const title = (body.split("\n").find((line) => line.trim()) ?? "Saved reply").replace(/[#*`>]/g, "").trim().slice(0, 60);
                button.disabled = true;
                api("/notes", { title, body: m.content }).then(() => { button.textContent = "Saved to Notes"; }, (x) => { button.disabled = false; fail(x); });
              }}>Save as note</button>}
            </div>}
          </div>)}
          {(incognito || ids[pane]) && msgs[pane].length > 0 && <div className="thread-actions">
            {!busy && <>
              <button onClick={() => redo(false)}>↻ Regenerate</button>
              <button onClick={() => redo(true)}>✎ Edit last message</button>
              {models.length > 1 && <select className="retry-with" value="" aria-label="Retry with another model" onChange={(e) => e.target.value && redo(false, e.target.value)}>
                <option value="">Retry with…</option>
                {models.filter((m) => m !== lastModel(pane)).map((m) => <option key={m}>{m}</option>)}
              </select>}
            </>}
            {ids[pane] && <details className="export-menu" key={ids[pane]}>
              <summary>⤓ Export</summary>
              <div>{["md", "docx", "pdf"].map((f) => <a key={f} href={`/api/chats/${ids[pane]}/export?format=${f}`} download>{f === "md" ? "Markdown" : f === "docx" ? "Word" : "PDF"}</a>)}</div>
            </details>}
          </div>}
          {away && <button type="button" className="jump" onClick={() => { follow.current = true; setAway(false); scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }}>↓ Latest</button>}
        </div>}
        {show("debug") && !folderMode && <div className="panes">
          {show("debug") && <section onClick={() => setPane("debug")}>
            <h2>Code Assistant</h2>
            <div className="body">
              {!answer && <p>{busy && pane === "debug" ? "Writing…" : "Ask a coding question below."}</p>}
              <FileReply text={answer} busy={busy && pane === "debug"} />
              <EarlierFiles replies={msgs.debug.filter((m) => m.role === "assistant").slice(0, -1).map((m) => m.content)} />
              {answer && (() => {
                const message = [...msgs.debug].reverse().find((item) => item.role === "assistant");
                return <div className="message-actions"><Speak text={answer} voice={ttsPreferences.voice} speed={ttsPreferences.speed} playbackId={message?.speakId} autoPlay={!!message?.speakId && message.speakId === autoSpeakId} /></div>;
              })()}
              {(() => { const message = [...msgs.debug].reverse().find((item) => item.role === "assistant"); return message && <ReplyInfo notes={{ ...replyNotes(message), knowledge_sources: undefined }} />; })()}
              {tag(lastModel("debug"), lastWhy("debug"))}
            </div>
          </section>}
        </div>}
        {writingDesk && <Humanizer msgs={msgs.humanize} source={source} setSource={setSource} busy={busy}
          onSend={(content) => { setPane("humanize"); send("humanize", content, files); }} onStop={() => abort.current?.abort()}
          onPaste={(e) => { const pasted = Array.from(e.clipboardData.files); if (pasted.length) { e.preventDefault(); attach(pasted); } }}
          tools={<>
            <label className="clip" title="Attach files" aria-label="Attach files"><Icon name="clip" />
              <input type="file" multiple hidden accept=".zip,.pdf,.docx,.epub,.html,.htm,.txt,.md,.csv" onChange={(e) => { attach(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
            </label>
            <Mic onText={(t) => setSource((old) => (old.trim() ? old.trimEnd() + " " : "") + t)} onError={setError} />
            {options}
          </>}
          actions={(output, latest) => {
            const message = [...msgs.humanize].reverse().find((item) => item.role === "assistant");
            return <div className="message-actions">
              <button type="button" className="copy" onClick={() => copyText(output).catch(fail)}>Copy</button>
              <Speak text={output} voice={ttsPreferences.voice} speed={ttsPreferences.speed} playbackId={latest ? message?.speakId : undefined} autoPlay={latest && !!message?.speakId && message.speakId === autoSpeakId} />
              {latest && message && <ReplyInfo notes={replyNotes(message)} />}
              {latest && tag(lastModel("humanize"), lastWhy("humanize"))}
            </div>;
          }} />}
        {nav === "Search" && <UniversalSearch onOpenChat={(id) => { openChat(id); }} onNavigate={(destination, result) => {
          if (destination === "files") { setNav("Settings"); setTab("Brain"); }
          else if (destination === "skills") { setNav("Settings"); setTab("Skills"); }
          else if (destination === "repositories") setNav("Repository Analysis");
          else if (destination === "prompts") setNav("Prompts");
          else if (destination === "discord") { setNav("Settings"); setTab("Discord"); }
          else { setNav("Settings"); setTab(result.type === "memory" || result.type === "note" ? "Memory" : "Projects"); }
        }} />}
        {nav === "Automations" && <Automations />}
        {nav === "Repository Analysis" && <RepositoryAnalysis projects={projects} admin={user.role === "admin"} onChange={reload} onUseRepository={useRepositoryInCopilot} />}
        {nav === "Prompts" && <Prompts builtIn={[...PRESETS, ...PROMPTS] as [string, Mode, string][]}
          onUse={(to, prompt) => { if (to === "humanize") setSource(prompt); else setText(prompt); go(to === "general" ? "Chat" : to === "humanize" ? "Humanizer" : "Code Copilot"); }} />}
        {nav === "Settings" && <SettingsNav tab={tab} admin={user.role === "admin"} onPick={setTab} />}
        {nav === "Settings" && tab === "Text-to-Speech" && <KokoroSettings preferences={ttsPreferences} onSave={saveTtsPreferences} isAdmin={user.role === "admin"} />}
        {nav === "Settings" && tab === "Discord" && <Discord models={models} />}
        {nav === "Settings" && tab === "Projects" && <Projects projects={projects} models={models} reload={reload} isAdmin={user.role === "admin"} />}
        {nav === "Settings" && tab === "Memory" && <MemorySettings isAdmin={user.role === "admin"} />}
        {nav === "Settings" && tab === "Brain" && <FilesSettings />}
        {nav === "Settings" && tab === "Local Models" && <LocalModels isAdmin={user.role === "admin"} showAuto={showAuto} selected={model} onSelect={chooseModel} onChange={() => refreshModels()} />}
        {nav === "Settings" && EXTRAS.includes(tab) && tab !== "Projects" && tab !== "Memory" && <Extras key={tab} view={tab} projects={projects} models={models} reload={reload} />}
        {nav === "Settings" && tab === "Remote Access" && user.role === "admin" && <PhoneAccess />}
        {nav === "Settings" && tab === "Link" && <Link admin={user.role === "admin"} />}
        {nav === "Settings" && tab === "About" && <About />}
        {nav === "Settings" && tab === "Help" && <Help />}
        {nav === "Settings" && tab === "System Center" && user.role === "admin" && <SystemCenter />}
        {nav === "Settings" && tab === "Notifications" && <div className="notification-page-scroll"><NotificationCenter /></div>}
        {nav === "Settings" && tab === "Users" && user.role === "admin" && <div className="list"><Accounts /></div>}
        {nav === "Settings" && tab === "Backups" && user.role === "admin" && <div className="list"><Snapshots /></div>}
        {nav === "Settings" && tab === "Activity Log" && user.role === "admin" && <div className="list"><ActivityLog /></div>}
        {nav === "Settings" && tab === "General" && <div className="list settings-general">
          <div className="card">
            <h2>Account</h2>
            <p>Signed in as <b>{user.username}</b> ({user.role})</p>
            <Account />
            {user.role === "admin" && <RecoveryCode />}
          </div>
          <ThisComputer />
          <div className="card"><RestoreMine /></div>
          <div className="card danger-card"><Danger admin={user.role === "admin"} /></div>
        </div>}
        {nav === "Projects" && <Projects projects={projects} models={models} reload={reload} isAdmin={user.role === "admin"} />}
        {nav === "Memory" && <MemorySettings isAdmin={user.role === "admin"} />}
        {EXTRAS.includes(nav) && nav !== "Projects" && nav !== "Memory" && <Extras view={nav} projects={projects} models={models} reload={reload} />}
        {asks.map((q) => <div className="card" key={q.id}>
          <b>{q.action === "remember" ? "Remember this?" : `Allow ${q.action.split("_").join(" ")}?`}</b> {typeof q.args.summary === "string" ? q.args.summary : Object.entries(q.args).filter(([k, v]) => k !== "id" && v).map(([, v]) => v).join(" | ")}
          <div className="row">{["approve", "reject"].map((c) => <button key={c} onClick={() => api(`/pending/${q.id}/${c}`, {}).then(() => setAsks((s) => s.filter((x) => x.id !== q.id)), fail)}>{c}</button>)}</div>
        </div>)}
        {notice && <p className="note" role="status">{notice}</p>}
        {error && (error.startsWith("Ollama unreachable")
          ? <div className="ollama-banner" role="alert">
              <span><b>Ollama isn't running.</b> Open it, then try again.</span>
              <button onClick={() => { setError(""); refreshModels(true); }}>Try again</button>
            </div>
          : <p className="err" role="alert" style={{ padding: "0 24px" }}>{error}</p>)}
        {work && <>
          <Attached items={files} onRemove={(i) => setFiles((s) => s.filter((_, n) => n !== i))} />
          {!writingDesk && <div className="composer">
            <textarea ref={box} rows={2} value={text} aria-label="Message Eshu" enterKeyHint={touch ? "enter" : "send"} autoCapitalize="sentences" onChange={(e) => setText(e.target.value)} placeholder={nav === "Research" ? "Ask a research question (searches the web)…" : nav === "Journal" ? "Write about your day…" : nav === "Chat" ? "Message Eshu…" : "Ask a coding question or describe a change…"}
              onPaste={(e) => { const pasted = Array.from(e.clipboardData.files); if (pasted.length) { e.preventDefault(); attach(pasted); } }}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !touch) { e.preventDefault(); send(pane, text, files); } }} />
            <div className="composer-bar">
            <label className="clip" title="Attach files or images" aria-label="Attach files or images"><Icon name="clip" />
              <input type="file" multiple hidden accept="image/*,.zip,.pdf,.docx,.epub,.html,.htm,.txt,.md,.csv,.json,.xml,.yaml,.yml,.log,.py,.ts,.tsx,.js,.jsx,.mjs,.css,.scss,.sql,.go,.rs,.java,.sh,.ps1,.bat,.vue,.svelte,.toml,.ini,.cfg" onChange={(e) => { attach(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
            </label>
            <Mic onText={(t) => setText((old) => (old.trim() ? old.trimEnd() + " " : "") + t)} onError={setError} />
              {options}
            {busy ? <button className="send" onClick={() => abort.current?.abort()}>Stop</button>
              : <button className="send" onClick={() => send(pane, text, files)}>Send</button>}
            </div>
          </div>}
          <div className="composer-status">
            {status && <small>{status}</small>}
            {attachmentStatus && <small role="status">{attachmentStatus}</small>}
            {nav === "Journal" && <small>Not a therapist. In a crisis, call or text 988 (US) or call 911.</small>}
          </div>
        </>}
      </main>
    </div>
  );
}
