import { useEffect, useId, useRef, useState } from "react";

type PlaybackState = "idle" | "loading" | "playing" | "paused";
type ActivePlayback = { id: string; audio: HTMLAudioElement; url: string; onRelease: () => void };
let activePlayback: ActivePlayback | null = null;
const autoPlayedIds = new Set<string>();

function releasePlayback(playback: ActivePlayback) {
  playback.audio.onended = null;
  playback.audio.onerror = null;
  playback.audio.pause();
  playback.audio.removeAttribute("src");
  playback.audio.load();
  URL.revokeObjectURL(playback.url);
  if (activePlayback === playback) activePlayback = null;
  playback.onRelease();
}

function toSpeechText(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " Code block omitted. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+[.)]\s+/gm, "")
    .replace(/^\s*>\s?/gm, "")
    .replace(/\*\*(.*?)\*\*/g, "$1")
    .replace(/__(.*?)__/g, "$1")
    .replace(/(?<!\*)\*(?!\*)(.*?)\*(?!\*)/g, "$1")
    .replace(/~~(.*?)~~/g, "$1")
    .replace(/<[^>]+>/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export default function Speak({
  text,
  voice,
  speed = 1,
  compact = true,
  label,
  playbackId,
  autoPlay = false,
}: {
  text: string;
  voice: string;
  speed?: number;
  compact?: boolean;
  label?: string;
  playbackId?: string;
  autoPlay?: boolean;
}) {
  const generatedId = useId();
  const id = playbackId || generatedId;
  const [state, setState] = useState<PlaybackState>("idle");
  const [error, setError] = useState("");
  const ownPlayback = useRef<ActivePlayback | null>(null);
  const disposed = useRef(false);

  function stop() {
    const playback = ownPlayback.current;
    if (playback) {
      releasePlayback(playback);
      ownPlayback.current = null;
    }
    setState("idle");
  }

  async function start() {
    if (state === "loading") return;
    const spoken = toSpeechText(text);
    if (!spoken) {
      setError("There is no readable text to speak.");
      return;
    }
    if (spoken.length > 6000) {
      setError("This response is too long to speak at once. Try a shorter response.");
      return;
    }

    setError("");
    setState("loading");
    try {
      const response = await fetch("/api/tts/synthesize", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: spoken, voice, speed }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(data?.detail ?? `Speech generation failed (${response.status}).`);
      }

      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.toLowerCase().includes("audio/wav")) {
        throw new Error(`Kokoro returned an unsupported audio type (${contentType || "unknown"}).`);
      }
      const blob = await response.blob();
      if (blob.size < 44) throw new Error("Kokoro returned an empty audio file.");
      const signature = new Uint8Array(await blob.slice(0, 12).arrayBuffer());
      if (String.fromCharCode(...signature.slice(0, 4)) !== "RIFF" || String.fromCharCode(...signature.slice(8, 12)) !== "WAVE") {
        throw new Error("Kokoro returned an invalid WAV file.");
      }

      if (disposed.current) return;
      if (activePlayback) releasePlayback(activePlayback);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.preload = "auto";
      const playback: ActivePlayback = { id, audio, url, onRelease: () => {} };
      playback.onRelease = () => {
        if (ownPlayback.current === playback) ownPlayback.current = null;
        if (!disposed.current) setState("idle");
      };
      ownPlayback.current = playback;
      activePlayback = playback;
      audio.onended = () => releasePlayback(playback);
      audio.onerror = () => {
        releasePlayback(playback);
        if (!disposed.current) setError("Your browser could not play this Kokoro audio file.");
      };
      await audio.play();
      if (!disposed.current && ownPlayback.current === playback) setState("playing");
    } catch (err) {
      if (ownPlayback.current) {
        releasePlayback(ownPlayback.current);
        ownPlayback.current = null;
      }
      if (!disposed.current) {
        setState("idle");
        setError((err as Error).message || "Could not generate speech.");
      }
    }
  }

  function pause() {
    const playback = ownPlayback.current;
    if (playback && activePlayback === playback) {
      playback.audio.pause();
      setState("paused");
    }
  }

  async function resume() {
    const playback = ownPlayback.current;
    if (playback && activePlayback === playback) {
      try {
        await playback.audio.play();
        setState("playing");
      } catch (err) {
        setError((err as Error).message || "Could not resume playback.");
      }
    }
  }

  useEffect(() => {
    disposed.current = false;
    return () => {
      disposed.current = true;
      const playback = ownPlayback.current;
      if (playback) releasePlayback(playback);
    };
  }, []);

  useEffect(() => {
    if (!autoPlay || autoPlayedIds.has(id)) return;
    autoPlayedIds.add(id);
    // Keep this in-memory guard small; it only prevents a completed reply from
    // unexpectedly replaying when its message component is remounted.
    if (autoPlayedIds.size > 500) {
      const oldest = autoPlayedIds.values().next().value;
      if (oldest) autoPlayedIds.delete(oldest);
    }
    void start();
  }, [autoPlay, id]);

  return <>
    {state === "loading" ? (
      <button type="button" className={compact ? "speak" : "speak speak-full"} disabled>Generating speech…</button>
    ) : state === "playing" ? (
      <>
        <button type="button" className={compact ? "speak" : "speak speak-full"} onClick={pause} aria-label="Pause speech">⏸ Pause</button>
        <button type="button" className="speak speak-stop" onClick={stop} aria-label="Stop speech">⏹ Stop</button>
      </>
    ) : state === "paused" ? (
      <>
        <button type="button" className={compact ? "speak" : "speak speak-full"} onClick={resume} aria-label="Resume speech">▶ Resume</button>
        <button type="button" className="speak speak-stop" onClick={stop} aria-label="Stop speech">⏹ Stop</button>
      </>
    ) : (
      <button type="button" className={compact ? "speak" : "speak speak-full"} onClick={() => void start()} title={label ?? "Speak response"} aria-label={label ?? "Speak response"}>
        {compact ? "🔊 Speak" : label ?? "▶ Test voice"}
      </button>
    )}
    {error && <small className="speak-error" role="status">{error}</small>}
  </>;
}
