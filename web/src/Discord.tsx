import { FormEvent, useEffect, useState } from "react";
import { request } from "./knowledgeApi";

type Info = {
  saved: boolean; connected: boolean; token_protected: boolean; allowed: string; model: string; lead: number;
  briefing: string; topics: string; checkin: string; briefing_audio: boolean; brief_summary: boolean; share_memory: boolean;
  share_notes: boolean; share_projects: boolean; share_brain: boolean; status: string; invite: string;
  city: string; sections: string[];
};

const SECTIONS = [["weather", "Weather"], ["calendar", "Today's calendar"], ["week", "Coming up this week"],
  ["todos", "To-do list"], ["notes", "Pinned notes"], ["news", "News headlines"]] as const;
const COMMANDS = ["ask", "research", "status", "new", "history", "speak", "join", "leave", "say", "remember", "memories", "forget", "projects",
  "project", "context", "briefing", "topics", "voice", "model", "calendar", "add", "todo", "checkin", "note", "notes", "markread", "help"];
const CHECKS = ["briefing_audio", "brief_summary", "share_memory", "share_notes", "share_projects", "share_brain"] as const;

export default function Discord({ models }: { models: string[] }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState("");
  const [audio, setAudio] = useState("");
  const load = () => request("/discord").then(setInfo, () => {});
  useEffect(() => () => { if (audio) URL.revokeObjectURL(audio); }, [audio]);
  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, []);

  async function attempt(work: () => Promise<string>) {
    setBusy(true); setMessage("");
    try { setMessage(await work()); }
    catch (e) { setMessage((e as Error).message); }
    finally { setBusy(false); load(); }
  }

  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    const picked = SECTIONS.map(([id]) => id).filter((id) => values["section_" + id] === "on");
    const body = { ...values, brief_sections: picked.join(",") || "none", lead: info?.lead ?? 30, tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
      ...Object.fromEntries(CHECKS.map((name) => [name, values[name] === "on"])) };
    attempt(async () => {
      const result = await request("/discord", body);
      (form.elements.namedItem("token") as HTMLInputElement).value = "";
      setPreview(""); setAudio("");
      return [result.restarted ? "Saved. Connecting…" : "Saved.", result.note].filter(Boolean).join(" ");
    });
  }

  function showPreview() {
    attempt(async () => {
      setAudio("");
      setPreview((await request("/discord/briefing/preview", {})).text);
      return "";
    });
  }

  function playPreview() {
    attempt(async () => {
      const response = await fetch("/api/discord/briefing/audio", { method: "POST", credentials: "same-origin" });
      if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? "Couldn't make the audio.");
      setAudio(URL.createObjectURL(await response.blob()));
      return "";
    });
  }

  if (!info) return null;
  const check = (name: (typeof CHECKS)[number], title: string, detail: string) => (
    <label className="knowledge-source">
      <input type="checkbox" name={name} defaultChecked={info[name]} />
      <span><strong>{title}</strong><small>{detail}</small></span>
    </label>);
  const steps = <>
    <ol>
      <li>In the <a href="https://discord.com/developers/applications" target="_blank" rel="noreferrer">Discord Developer Portal</a>, create a New Application.</li>
      <li>Open its <strong>Bot</strong> page, choose <strong>Reset Token</strong> and copy the token.</li>
      <li>In Discord, turn on Settings → Advanced → Developer Mode, then right-click your name and choose <strong>Copy User ID</strong>.</li>
      <li>Paste both below and save. Then use <strong>Add bot to server</strong>.</li>
    </ol>
    <small>No privileged intents are needed.</small>
  </>;
  const { saved: _saved, connected, token_protected, status, invite, ...settings } = info;

  return (
    <section className="knowledge-page">
      <div className="knowledge-heading"><div><h2>Discord</h2><p>Chat with Eshu from Discord and get your briefing and reminders there. Eshu has to be running (the tray is enough).</p></div></div>

      <div className="knowledge-panel">
        <div className={"discord-state" + (connected ? " on" : "")}><i /><strong>{status}</strong></div>
        {info.saved && <div className="discord-actions">
          {invite && <a href={invite} target="_blank" rel="noreferrer">Add bot to server</a>}
          <button type="button" disabled={busy || !connected} onClick={() => attempt(async () => { await request("/discord/test", {}); return "Sent. Check your direct messages."; })}>Send test message</button>
          <button type="button" className="danger-outline" disabled={busy} onClick={() => confirm("Turn off the bot, delete its token and its Discord chat history?")
            && attempt(async () => { await request("/discord/remove", {}); return "Bot turned off."; })}>Turn off and delete token</button>
        </div>}
        {message && <p className="knowledge-status" role="status">{message}</p>}
      </div>

      {connected
        ? <details className="knowledge-panel"><summary>Setup steps</summary>{steps}</details>
        : <div className="knowledge-panel"><h3>Setup</h3>{steps}</div>}

      {/* Remounts when saved values change, for example after a slash command */}
      <form className="discord-form" key={JSON.stringify(settings) + info.saved} onSubmit={save}>
        <div className="knowledge-panel">
          <h3>Connection</h3>
          <label className="field">Bot token
            <input type="password" name="token" autoComplete="off" placeholder={info.saved ? "Saved. Paste a new one to replace it" : "Paste the bot token"} required={!info.saved} />
            {token_protected && <small>Kept in Windows Credential Manager.</small>}
          </label>
          <label className="field">Your Discord user ID
            <input name="allowed" defaultValue={info.allowed} placeholder="For example 123456789012345678" required />
            <small>You can add more people with commas. Only the first ID, yours, can see anything from Eshu.</small>
          </label>
          <label className="field">Model
            <select name="model" defaultValue={info.model}>
              <option value="">Auto (best fit)</option>
              {models.map((m) => <option key={m}>{m}</option>)}
            </select>
          </label>
        </div>

        <div className="knowledge-panel">
          <h3>Daily messages</h3>
          <div className="discord-pair">
            <label className="field">Morning briefing (empty for off)<input type="time" name="briefing" defaultValue={info.briefing} /></label>
            <label className="field">Evening check-in (empty for off)<input type="time" name="checkin" defaultValue={info.checkin} /></label>
          </div>
          <label className="field">News topics<input name="topics" defaultValue={info.topics} maxLength={300} placeholder="For example: AI, space, Florida" /></label>
          <label className="field">City for weather (empty for off)
            <input name="city" defaultValue={info.city} maxLength={80} placeholder="For example: Austin, TX" />
            <small>The city is sent to Open-Meteo, a free weather service.</small>
          </label>
          <fieldset className="discord-sections">
            <legend>In the briefing</legend>
            {SECTIONS.map(([id, label]) => <label key={id}><input type="checkbox" name={"section_" + id} defaultChecked={info.sections.includes(id)} />{label}</label>)}
            <small>Turning on pinned notes sends their titles and first lines through Discord.</small>
          </fieldset>
          <p className="system-muted">Event reminders are set in Calendar, and Notifications decides whether they reach Discord.</p>
          {check("brief_summary", "Summarize the news", "Your local model adds a few sentences per topic. Each is checked against the articles and dropped if it can't be confirmed. Takes a few minutes longer.")}
          {check("briefing_audio", "Attach an audio briefing", "Uses the voice and speed from Settings → Text-to-Speech.")}
        </div>

        <div className="knowledge-panel">
          <h3>What Discord can see</h3>
          <p>Only in your own direct messages, never in servers. Replies pass through Discord's servers, including anything quoted from these. Upcoming calendar events are always available there. Journal entries and Eshu chats never are.</p>
          <div className="knowledge-sources">
            {check("share_memory", "Memories", "What's saved on the Memory page.")}
            {check("share_notes", "Notes", "Your saved notes.")}
            {check("share_projects", "Project files", "For the project you pick with /project, including its linked folder.")}
            {check("share_brain", "Brain", "Books and documents you added in Settings → Brain.")}
          </div>
        </div>

        <div><button className="send" disabled={busy}>{info.saved ? "Save" : "Start bot"}</button></div>
      </form>

      <div className="knowledge-panel">
        <h3>Try the briefing</h3>
        <p>Shows what would be sent now, using your saved settings. Nothing goes to Discord.</p>
        <div className="discord-actions">
          <button type="button" disabled={busy} onClick={showPreview}>{preview ? "Refresh preview" : "Preview"}</button>
          {preview && <button type="button" disabled={busy} onClick={playPreview}>Make audio</button>}
        </div>
        {busy && <p className="system-muted">Working…</p>}
        {audio && <audio className="discord-audio" controls autoPlay src={audio} />}
        {preview && <pre className="discord-preview">{preview.replace(/\*\*|`|^-# /gm, "").replace(/ <https?:[^>]+>/g, "")}</pre>}
      </div>

      <details className="knowledge-panel">
        <summary>Commands</summary>
        <p>{COMMANDS.map((c) => <code key={c}>/{c} </code>)}</p>
        <small>Send <code>/help</code> to the bot for what each one does. In a server, @mention the bot to chat.</small>
      </details>
    </section>
  );
}
