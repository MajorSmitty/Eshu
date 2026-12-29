import { useState } from "react";
import Markdown from "./Markdown";

type CodeFile = { name: string; content: string };
const BLOCK = /^=== FILE: (.+?) ===[ \t]*\n([\s\S]*?)^=== END ===[ \t]*$/gm;

function parse(text: string) {
  const files: CodeFile[] = [];
  let rest = text.replace(BLOCK, (_, name: string, body: string) => {
    // Some models wrap the file in a code fence anyway
    const fenced = body.match(/^```[\w+-]*\n([\s\S]*?)\n```\s*$/);
    files.push({ name: name.trim(), content: fenced && !/\.md$/i.test(name) ? fenced[1] + "\n" : body });
    return "";
  });
  const open = rest.search(/^=== FILE: /m); // still streaming, or cut off
  if (open >= 0) rest = rest.slice(0, open);
  return { files, rest, unfinished: open >= 0 };
}

function save(name: string, blob: Blob) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

function Downloads({ files }: { files: CodeFile[] }) {
  const [problem, setProblem] = useState("");
  async function zip() {
    setProblem("");
    const res = await fetch("/api/files/zip", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ files }),
    }).catch(() => null);
    if (res?.ok) save("eshu-files.zip", await res.blob());
    else setProblem("Couldn't make the ZIP. Download the files one at a time.");
  }
  return (
    <>
      {files.map((file, i) => <details className="card" key={i}>
        <summary>{file.name}</summary>
        <button onClick={() => save(file.name.split(/[\\/]/).pop() || "file.txt", new Blob([file.content]))}>Download</button>
        <pre style={{ overflowX: "auto" }}>{file.content}</pre>
      </details>)}
      {files.length > 1 && <button onClick={zip}>Download all as ZIP</button>}
      {problem && <p role="alert">{problem}</p>}
    </>
  );
}

export default function FileReply({ text, busy }: { text: string; busy: boolean }) {
  const { files, rest, unfinished } = parse(text);
  return (
    <>
      {rest.split(/```/).map((part, i) => i % 2
        ? <pre className="card" key={i}>{part.replace(/^.*\n/, "").trimEnd().split("\n").map((l, n) => <div key={n}><i>{n + 1}</i><span>{l}</span></div>)}</pre>
        : part.trim() && <div className="card" key={i}><Markdown text={part.trim()} /></div>)}
      <Downloads files={files} />
      {unfinished && <p role="status">{busy ? "Writing a file…" : "A file was cut off, so it can't be downloaded. Ask for one file at a time."}</p>}
    </>
  );
}

export function EarlierFiles({ replies }: { replies: string[] }) {
  const older = replies.map((reply) => parse(reply).files).filter((files) => files.length).reverse();
  if (!older.length) return null;
  return (
    <details>
      <summary>Earlier files in this chat</summary>
      {older.map((files, i) => <Downloads key={i} files={files} />)}
    </details>
  );
}
