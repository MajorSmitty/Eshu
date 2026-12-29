import { useCallback, useEffect, useState } from "react";
import Speak from "./Speak";

export type TtsPreferences = { voice: string; speed: number; auto_speak: boolean };

const VOICES = [
  { value: "af_heart", label: "Heart — American English (female)" },
  { value: "af_bella", label: "Bella — American English (female)" },
  { value: "af_nicole", label: "Nicole — American English (female)" },
  { value: "af_sarah", label: "Sarah — American English (female)" },
  { value: "af_sky", label: "Sky — American English (female)" },
  { value: "af_nova", label: "Nova — American English (female)" },
  { value: "am_adam", label: "Adam — American English (male)" },
  { value: "am_michael", label: "Michael — American English (male)" },
  { value: "am_fenrir", label: "Fenrir — American English (male)" },
  { value: "am_puck", label: "Puck — American English (male)" },
  { value: "bf_emma", label: "Emma — British English (female)" },
  { value: "bf_isabella", label: "Isabella — British English (female)" },
  { value: "bm_george", label: "George — British English (male)" },
  { value: "bm_daniel", label: "Daniel — British English (male)" },
];

type VoiceFiles = { downloaded: boolean; downloading: boolean; size_bytes: number; percent: number; error: string };

export default function KokoroSettings({
  preferences,
  onSave,
  isAdmin,
}: {
  isAdmin: boolean;
  preferences: TtsPreferences;
  onSave: (preferences: TtsPreferences) => Promise<void>;
}) {
  const [draft, setDraft] = useState<TtsPreferences>(preferences);
  const [voice, setVoice] = useState<VoiceFiles | null>(null);
  const [problem, setProblem] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => { setDraft(preferences); }, [preferences]);

  const call = useCallback(async (path: string, method = "GET") => {
    try {
      const response = await fetch("/api/tts" + path, { method, credentials: "same-origin" });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(data?.detail || "Couldn't check the voice files.");
      setVoice(data);
      setProblem("");
    } catch (err) {
      setProblem((err as Error).message);
    }
  }, []);

  useEffect(() => { void call("/health"); }, [call]);
  // While downloading, or until first use has loaded the files, keep the status current.
  useEffect(() => {
    const timer = window.setInterval(() => void call("/health"), voice?.downloading ? 1000 : 10000);
    return () => window.clearInterval(timer);
  }, [voice?.downloading, call]);

  const remove = () => {
    if (window.confirm("Remove the voice files? Speech will download them again when needed.")) void call("/files", "DELETE");
  };

  async function save() {
    setSaving(true);
    setMessage("");
    try {
      await onSave(draft);
      setMessage("Text-to-speech preferences saved. Discord and morning briefings use the same voice and speed.");
    } catch (err) {
      setMessage((err as Error).message || "Could not save text-to-speech preferences.");
    } finally {
      setSaving(false);
    }
  }

  return <section className="list tts-settings-page">
    <h2>Text-to-Speech</h2>
    <p>Speech is made on this computer. Your voice and speed also apply on your other devices, in Discord replies and in morning briefings.</p>
    <div className="card kokoro-settings">
      <h3>Kokoro voice</h3>
      <label className="kokoro-voice-label">
        Default voice
        <select value={draft.voice} onChange={(event) => setDraft((old) => ({ ...old, voice: event.target.value }))} aria-label="Default Kokoro voice">
          {VOICES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
      </label>
      <div className="kokoro-settings-actions">
        <Speak text="Hello! This is Eshu speaking with the voice and speed you selected." voice={draft.voice} speed={draft.speed} compact={false} />
      </div>
    </div>

    <div className="card kokoro-settings">
      <h3>Voice files</h3>
      <p className="kokoro-status" role="status">
        {!voice ? "Checking…"
          : voice.downloading ? `Downloading… ${voice.percent}%`
          : voice.downloaded ? `Installed on this computer (${Math.round(voice.size_bytes / 1048576)} MB). Speech works offline.`
          : "Not downloaded yet. About 120 MB, needed once."}
      </p>
      {voice?.downloading && <progress max={100} value={voice.percent} aria-label="Voice download" />}
      {(problem || voice?.error) && <p className="out" role="alert">{problem || voice?.error}</p>}
      <div className="kokoro-settings-actions">
        {voice && !voice.downloaded && <button type="button" onClick={() => void call("/download", "POST")} disabled={voice.downloading}>{voice.downloading ? "Downloading…" : "Download now"}</button>}
        {voice?.downloaded && isAdmin && <button type="button" onClick={remove}>Remove voice files</button>}
      </div>
    </div>

    <div className="card kokoro-settings">
      <h3>Speech speed</h3>
      <label className="tts-speed-control">
        <span>Speed <strong>{draft.speed.toFixed(2)}×</strong></span>
        <input type="range" min="0.75" max="1.25" step="0.05" value={draft.speed}
          onChange={(event) => setDraft((old) => ({ ...old, speed: Number(event.target.value) }))}
          aria-label="Kokoro speech speed" />
        <span className="tts-range-labels"><small>Slower</small><small>Normal</small><small>Faster</small></span>
      </label>
      <p className="muted-note">Adjusts delivery speed while retaining the selected Kokoro voice.</p>
    </div>

    <div className="card kokoro-settings">
      <h3>Automatic speech</h3>
      <label className="tts-toggle-row">
        <input type="checkbox" checked={draft.auto_speak}
          onChange={(event) => setDraft((old) => ({ ...old, auto_speak: event.target.checked }))} />
        <span><strong>Automatically speak assistant responses</strong><small>When enabled, new browser replies play aloud after generation. Incognito chats follow this preference too.</small></span>
      </label>
      <p className="muted-note">Long responses over 6,000 characters are not auto-played. You can still use the Speak controls on individual responses.</p>
    </div>

    <div className="tts-save-row">
      <button className="send" type="button" onClick={() => void save()} disabled={saving}>{saving ? "Saving…" : "Save"}</button>
      {message && <small role="status" className="tts-save-message">{message}</small>}
    </div>
    <small className="kokoro-license">Voices by Kokoro, under the Apache 2.0 license.</small>
  </section>;
}
