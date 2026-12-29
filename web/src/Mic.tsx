import { useEffect, useRef, useState } from "react";
import Icon from "./Icon";

export default function Mic({ onText, onError }: { onText: (t: string) => void; onError: (m: string) => void }) {
  const [state, setState] = useState<"idle" | "recording" | "working">("idle");
  const recorder = useRef<MediaRecorder | null>(null);
  // Release the microphone if the screen changes while recording.
  useEffect(() => () => {
    const r = recorder.current;
    if (r && r.state !== "inactive") { r.onstop = null; r.stop(); r.stream.getTracks().forEach((t) => t.stop()); }
  }, []);

  async function toggle() {
    if (state === "recording") return recorder.current?.stop();
    onError("");
    if (!window.isSecureContext || !navigator.mediaDevices) {
      return onError("Voice typing needs the secure (https) address. Turn it on in Settings → Remote Access on the computer running Eshu.");
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks: Blob[] = [];
      const r = new MediaRecorder(stream);
      r.ondataavailable = (e) => chunks.push(e.data);
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setState("working");
        try {
          const body = new FormData();
          body.set("file", new Blob(chunks, { type: r.mimeType }), "speech.webm");
          const res = await fetch("/api/transcribe", { method: "POST", body });
          const data = await res.json().catch(() => null);
          if (!res.ok) throw new Error(data?.detail ?? "Voice to text failed. The first use needs internet to download the model.");
          if (data.text) onText(data.text); else onError("I didn't hear any speech.");
        } catch (e) { onError((e as Error).message); }
        setState("idle");
      };
      recorder.current = r;
      r.start();
      setState("recording");
    } catch {
      onError("Microphone unavailable. Allow microphone access for this page and try again.");
    }
  }

  const label = state === "recording" ? "Stop recording" : state === "working" ? "Transcribing" : "Record a voice message";
  return <button type="button" title={label} aria-label={label} disabled={state === "working"} onClick={toggle}>
    {state === "working" ? "…" : <Icon name={state === "recording" ? "stop" : "mic"} />}
  </button>;
}
