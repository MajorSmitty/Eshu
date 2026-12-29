import { ClipboardEvent, ReactNode, useEffect, useMemo, useState } from "react";
import Markdown from "./Markdown";

type Msg = { role: string; content: string };
const TONES = ["Natural", "Warm", "Casual", "Professional", "Confident", "Storyteller"];
const LENGTHS = ["About the same", "Shorter", "Longer"];
const HEADER = /^(?:Tone: [^\n]*\n|Length: [^\n]*\n)+---\n/;

export const withoutOptions = (text: string) => text.replace(HEADER, "");

/** Each rewrite, paired with the text the person started from. */
function versions(msgs: Msg[]) {
  const list: { source: string; output: string }[] = [];
  let source = "";
  msgs.forEach((m) => {
    if (m.role === "user" && !/^Revise (your last rewrite|this version)/.test(m.content)) source = withoutOptions(m.content);
    else if (m.role === "assistant" && m.content) list.push({ source, output: m.content });
  });
  return list;
}

/** Word-by-word differences, or null when the texts are too long to compare quickly. */
function diff(before: string, after: string) {
  const a = before.split(/(\s+)/).filter(Boolean), b = after.split(/(\s+)/).filter(Boolean);
  if (a.length * b.length > 9_000_000) return null;
  const table = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
  const out: { kind: "same" | "add" | "cut"; text: string }[] = [];
  const push = (kind: "same" | "add" | "cut", text: string) => {
    const last = out[out.length - 1];
    if (last?.kind === kind) last.text += text; else out.push({ kind, text });
  };
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { push("same", a[i]); i++; j++; }
    else if (j < b.length && (i === a.length || table[i][j + 1] >= table[i + 1][j])) push("add", b[j++]);
    else push("cut", a[i++]);
  }
  return out;
}

export default function Humanizer({ msgs, source, setSource, busy, onSend, onStop, onPaste, tools, actions }: {
  msgs: Msg[]; source: string; setSource: (text: string) => void; busy: boolean;
  onSend: (content: string) => void; onStop: () => void; onPaste: (e: ClipboardEvent) => void;
  tools: ReactNode; actions: (output: string, latest: boolean) => ReactNode;
}) {
  const [tone, setTone] = useState(TONES[0]);
  const [length, setLength] = useState(LENGTHS[0]);
  const [viewing, setViewing] = useState<number | null>(null);
  const [changes, setChanges] = useState(false);
  const all = useMemo(() => versions(msgs), [msgs]);
  useEffect(() => { setViewing(null); }, [msgs.length]);
  const at = viewing === null || viewing >= all.length ? all.length - 1 : viewing;
  const current = all[at];
  const writing = busy && msgs.length > 0 && msgs[msgs.length - 1].role === "assistant";
  const latest = at === all.length - 1;
  const marked = useMemo(() => changes && current && !writing ? diff(current.source, current.output) : null, [changes, current, writing]);

  function rewrite() {
    const text = withoutOptions(source).trim();
    if (!text || busy) return;
    const options = (tone !== TONES[0] ? `Tone: ${tone.toLowerCase()}\n` : "") + (length !== LENGTHS[0] ? `Length: ${length.toLowerCase()}\n` : "");
    onSend(options ? `${options}---\n${text}` : text);
  }
  const revise = (how: string) => onSend(latest ? `Revise your last rewrite: ${how}.` : `Revise this version: ${how}.\n---\n${current.output}`);

  return <div className="humanizer">
    <section>
      <h3>Your text</h3>
      <textarea value={source} aria-label="Text to rewrite" placeholder="Paste the text you want to sound natural…" onChange={(e) => setSource(e.target.value)} onPaste={onPaste}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); rewrite(); } }} />
      <div className="humanizer-bar">
        {tools}
        <label>Tone<select value={tone} onChange={(e) => setTone(e.target.value)}>{TONES.map((t) => <option key={t}>{t}</option>)}</select></label>
        <label>Length<select value={length} onChange={(e) => setLength(e.target.value)}>{LENGTHS.map((t) => <option key={t}>{t}</option>)}</select></label>
        {busy ? <button className="send" onClick={onStop}>Stop</button>
          : <button className="send" disabled={!source.trim()} onClick={rewrite} title="Ctrl+Enter">Rewrite</button>}
      </div>
    </section>
    <section>
      <div className="humanizer-head">
        <h3>Rewrite</h3>
        {all.length > 1 && <span>
          <button type="button" aria-label="Earlier version" disabled={at <= 0} onClick={() => setViewing(at - 1)}>‹</button>
          Version {at + 1} of {all.length}
          <button type="button" aria-label="Later version" disabled={latest} onClick={() => setViewing(at + 1)}>›</button>
        </span>}
        {current && <label><input type="checkbox" checked={changes} onChange={(e) => setChanges(e.target.checked)} /> Show changes</label>}
      </div>
      <div className="humanizer-output">
        {!current ? <p className="muted">{busy ? "Writing…" : "Your rewrite appears here."}</p>
          : marked ? <div className="diff">{marked.map((part, i) => part.kind === "add" ? <ins key={i}>{part.text}</ins> : part.kind === "cut" ? <del key={i}>{part.text}</del> : <span key={i}>{part.text}</span>)}</div>
          : <>{changes && !writing && <p className="muted">These texts are too long to compare.</p>}<Markdown text={current.output} /></>}
      </div>
      {current && !writing && <>
        {actions(current.output, latest)}
        <div className="humanizer-bar">{["Warmer", "More conversational", "Shorter", "Expand and refine"].map((t) =>
          <button key={t} disabled={busy} onClick={() => revise(t.toLowerCase())}>{t}</button>)}</div>
      </>}
    </section>
  </div>;
}
