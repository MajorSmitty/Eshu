import { useEffect, useState } from "react";
import Markdown from "./Markdown";
import { request } from "./knowledgeApi";

type Topic = { title: string; text: string };

export default function Help() {
  const [topics, setTopics] = useState<Topic[]>([]);
  const [find, setFind] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { request("/help").then(setTopics, (e) => setError(e.message)); }, []);
  const word = find.trim().toLowerCase();
  const shown = topics.filter((t) => !word || (t.title + " " + t.text).toLowerCase().includes(word));
  return <div className="list help-page">
    <h2>Help</h2>
    <p className="system-muted">You can also ask in chat, for example "How do I use Eshu on my phone?"</p>
    <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search help" aria-label="Search help" />
    {error && <p className="event-error" role="alert">{error}</p>}
    {shown.map((t) => <details className="card" key={t.title + word} open={!!word && shown.length <= 2}>
      <summary>{t.title}</summary>
      <Markdown text={t.text} />
    </details>)}
    {!error && topics.length > 0 && !shown.length && <p>Nothing matches. Try another word.</p>}
  </div>;
}
