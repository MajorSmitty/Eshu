import Markdown from "./Markdown";

export type Source = { type: string; id: number; title: string; score: number; snippet?: string; line_start?: number; line_end?: number };
export type ReplyNotes = { knowledge_sources?: Source[]; skills?: string[]; quote_check?: { name: string; found: boolean }[]; why?: string };

const LIST = "\n\n**Sources**\n\n";

/** A research reply ends with its source list; this takes the two apart. */
export function splitSources(text: string) {
  const at = text.lastIndexOf(LIST);
  if (at < 0) return { body: text, sources: [] as { n: number; title: string; url: string }[] };
  const sources = text.slice(at + LIST.length).split("\n").flatMap((line) => {
    const found = line.match(/^- \[(\d+)\] (.*): (https?:\/\/\S+)$/);
    return found ? [{ n: Number(found[1]), title: found[2], url: found[3] }] : [];
  });
  return sources.length ? { body: text.slice(0, at), sources } : { body: text, sources };
}

export function ReplyText({ text }: { text: string }) {
  const { body, sources } = splitSources(text);
  if (!sources.length) return <Markdown text={text} />;
  // Turn [2] into a link to source 2, leaving code alone.
  const linked = body.split(/(```[\s\S]*?```|`[^`\n]*`)/).map((part, i) => i % 2 ? part :
    part.replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g, (whole, list: string) => {
      const links = list.split(",").map((n) => {
        const source = sources.find((s) => s.n === Number(n));
        return source ? `[\\[${source.n}\\]](${source.url.replace(/\(/g, "%28").replace(/\)/g, "%29")})` : "";
      });
      return links.every(Boolean) ? links.join(" ") : whole;
    })).join("");
  return <>
    <Markdown text={linked} />
    <details className="message-context sources">
      <summary>Sources ({sources.length})</summary>
      <ol>{sources.map((s) => <li key={s.n} value={s.n}><a href={s.url} target="_blank" rel="noreferrer">{s.title || s.url}</a> <small>{new URL(s.url).hostname}</small></li>)}</ol>
    </details>
  </>;
}

/** One quiet line saying what shaped a reply. */
export function ReplyInfo({ notes }: { notes: ReplyNotes }) {
  const sources = notes.knowledge_sources ?? [], skills = notes.skills ?? [], quotes = notes.quote_check ?? [];
  const unverified = quotes.filter((q) => !q.found).length;
  if (!sources.length && !skills.length && !quotes.length) return null;
  const summary = [
    skills.length ? `Skill: ${skills.join(", ")}` : "",
    sources.length ? `${sources.length} source${sources.length === 1 ? "" : "s"}` : "",
    unverified ? `${unverified} quote${unverified === 1 ? "" : "s"} not found` : "",
  ].filter(Boolean).join(" · ");
  return <details className={"message-context" + (unverified ? " warn" : "")}>
    <summary>{summary || "Quotes checked"}</summary>
    <div>
      {sources.map((s) => <span key={`${s.type}-${s.id}`}>
        <b>{s.type.split("_").join(" ")}</b> {s.title}{s.line_start ? `:L${s.line_start}-L${s.line_end ?? s.line_start}` : ""}
        {s.snippet && <em>{s.snippet}</em>}
      </span>)}
      {quotes.map((q, i) => <span key={i}><b>Quote from {q.name}</b> {q.found ? "found in the material" : "NOT found, check it yourself"}</span>)}
    </div>
  </details>;
}
