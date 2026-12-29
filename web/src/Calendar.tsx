import { FormEvent, useEffect, useRef, useState } from "react";
import { request } from "./knowledgeApi";

type CalEvent = {
  id: number; title: string; at: string; end_at: string; all_day: number; location: string; label: string;
  repeat: string; repeat_until: string; remind: number; series_at: string;
};
type Draft = { event?: CalEvent; date: string };

const LABELS: Record<string, string> = { Work: "#2563eb", Personal: "#15803d", Family: "#7e22ce", Health: "#b91c1c", Social: "#c2410c", Travel: "#0f766e" };
const REMIND: [number, string][] = [[-1, "No reminder"], [0, "At start time"], [10, "10 minutes before"], [30, "30 minutes before"],
  [60, "1 hour before"], [120, "2 hours before"], [1440, "1 day before"], [10080, "1 week before"]];
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const parse = (day: string) => new Date(day.slice(0, 10) + "T00:00");
const clock = (at: string) => new Date(at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const longDay = (day: string) => parse(day).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
const times = (e: CalEvent) => e.all_day ? "All day" : clock(e.at) + (e.end_at && e.end_at !== e.at ? ` – ${clock(e.end_at)}` : "");
const lastDay = (e: CalEvent) => (e.end_at || e.at).slice(0, 10);
const tint = (label: string) => LABELS[label] ?? "#c9283a";

function EventRow({ event, onOpen }: { event: CalEvent; onOpen: () => void }) {
  return <button className="event-row" style={{ borderLeftColor: tint(event.label) }} onClick={onOpen}>
    <time>{times(event)}</time>
    <span><strong>{event.title}</strong>
      <small>{[event.location, event.label, event.repeat ? `Repeats ${event.repeat}` : ""].filter(Boolean).join(" · ")}</small></span>
  </button>;
}

function EventForm({ draft, defaultRemind, onClose, onSaved }: { draft: Draft; defaultRemind: number; onClose: () => void; onSaved: (day: string) => void }) {
  const event = draft.event;
  // Editing a repeating event changes the whole series, so the form shows its first date.
  const first = event?.series_at ?? "";
  const startDay = event ? (first || event.at).slice(0, 10) : draft.date;
  const span = event?.end_at ? Math.round((parse(event.end_at).getTime() - parse(event.at).getTime()) / 86400000) : 0;
  const [allDay, setAllDay] = useState(!!event?.all_day);
  const [repeat, setRepeat] = useState(event?.repeat ?? "");
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const usual = REMIND.find(([m]) => m === defaultRemind)?.[1] ?? `${defaultRemind} minutes before`;

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const day = String(f.get("date")), time = allDay ? "00:00" : String(f.get("time"));
    const until = String(f.get("end_date") ?? ""), end = String(f.get("end_time") ?? "");
    let end_at = "";
    if (allDay && until) {
      if (until < day) return setError("The last day is before the first day.");
      end_at = `${until}T00:00`;
    } else if (!allDay && end) {
      const over = parse(day);
      if (end < time) over.setDate(over.getDate() + 1);  // runs past midnight
      end_at = `${iso(over)}T${end}`;
    }
    try {
      await request(event ? `/events/${event.id}` : "/events", {
        title: f.get("title"), when: `${day}T${time}`, end_at, all_day: allDay, repeat, repeat_until: repeat ? f.get("repeat_until") : "",
        remind: Number(f.get("remind")), location: f.get("location"), label: f.get("label"),
      });
      onSaved(day);
    } catch (x) { setError((x as Error).message); }
  }
  async function remove(only: boolean) {
    if (!confirm(only ? `Delete only the ${longDay(event!.at)} one?` : event!.repeat ? "Delete the whole repeating series?" : "Delete this event?")) return;
    try { await request(`/events/${event!.id}/delete`, { date: only ? event!.at.slice(0, 10) : "" }); onSaved(event!.at.slice(0, 10)); }
    catch (x) { setError((x as Error).message); }
  }

  return <dialog className="event-dialog" ref={dialog} onClose={onClose}>
    <form onSubmit={save}>
      <h3>{event ? "Edit event" : "New event"}</h3>
      {event?.repeat && <p className="system-muted">Changes apply to every repeat.</p>}
      <input name="title" placeholder="Event name" aria-label="Event name" defaultValue={event?.title} required autoFocus />
      <label className="check"><input type="checkbox" checked={allDay} onChange={(e) => setAllDay(e.target.checked)} /> All day</label>
      <div className="event-fields">
        <label>Date<input name="date" type="date" defaultValue={startDay} required /></label>
        {allDay
          ? <label key="days">Last day (optional)<input name="end_date" type="date" defaultValue={event?.all_day && span > 0 ? iso(new Date(parse(startDay).getTime() + span * 86400000 + 43200000)) : ""} /></label>
          : <>
            <label>Start<input name="time" type="time" defaultValue={event && !event.all_day ? event.at.slice(11, 16) : "09:00"} required /></label>
            <label>End (optional)<input name="end_time" type="time" defaultValue={event && !event.all_day && event.end_at ? event.end_at.slice(11, 16) : ""} /></label>
          </>}
        <label>Repeats<select value={repeat} onChange={(e) => setRepeat(e.target.value)}>
          <option value="">Never</option><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option><option value="yearly">Yearly</option>
        </select></label>
        {repeat && <label>Until (optional)<input name="repeat_until" type="date" defaultValue={event?.repeat_until} /></label>}
        <label>Reminder<select name="remind" defaultValue={event?.remind ?? -2}>
          <option value={-2}>Usual ({usual.toLowerCase()})</option>
          {REMIND.map(([m, text]) => <option key={m} value={m}>{text}</option>)}
          {event && event.remind >= 0 && !REMIND.some(([m]) => m === event.remind) && <option value={event.remind}>{event.remind} minutes before</option>}
        </select></label>
        <label>Label<select name="label" defaultValue={event?.label ?? ""}><option value="">None</option>{Object.keys(LABELS).map((l) => <option key={l}>{l}</option>)}</select></label>
      </div>
      <input name="location" placeholder="Location (optional)" aria-label="Location" defaultValue={event?.location} />
      {error && <p className="event-error" role="alert">{error}</p>}
      <div className="event-actions">
        {event?.repeat && <button type="button" className="danger-outline" onClick={() => void remove(true)}>Delete this one</button>}
        {event && <button type="button" className="danger-outline" onClick={() => void remove(false)}>{event.repeat ? "Delete all" : "Delete"}</button>}
        <button type="button" className="event-cancel" onClick={() => dialog.current?.close()}>Cancel</button>
        <button className="primary">{event ? "Save" : "Add event"}</button>
      </div>
    </form>
  </dialog>;
}

export default function CalendarView() {
  const today = iso(new Date());
  const [view, setView] = useState<"month" | "upcoming">("month");
  const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const [day, setDay] = useState(today);
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [remind, setRemind] = useState(30);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [status, setStatus] = useState("");
  const [version, setVersion] = useState(0);
  const upload = useRef<HTMLInputElement>(null);

  const cells = Array.from({ length: 42 }, (_, i) => new Date(month.getFullYear(), month.getMonth(), i + 1 - month.getDay()));
  const needle = query.trim();
  const listing = view === "upcoming" || !!needle;

  useEffect(() => {
    let current = true;
    const later = new Date(); later.setDate(later.getDate() + 90);
    const path = needle ? `/events?q=${encodeURIComponent(needle)}`
      : view === "upcoming" ? `/events?start=${today}&end=${iso(later)}`
        : `/events?start=${iso(cells[0])}&end=${iso(cells[41])}`;
    request(path).then((d) => { if (current) { setEvents(d.items); setRemind(d.default_remind); } }, (e) => setStatus(e.message));
    return () => { current = false; };
  }, [month, view, needle, version]);

  const reload = () => setVersion((v) => v + 1);
  const move = (n: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + n, 1));
  const goToday = () => { setMonth(new Date(new Date().getFullYear(), new Date().getMonth(), 1)); setDay(today); };
  const on = (date: string) => events.filter((e) => e.at.slice(0, 10) <= date && date <= lastDay(e));
  const days: [string, CalEvent[]][] = [];
  if (listing) for (const e of events) {
    const date = !needle && e.at.slice(0, 10) < today ? today : e.at.slice(0, 10);
    if (days[days.length - 1]?.[0] !== date) days.push([date, []]);
    days[days.length - 1][1].push(e);
  }

  async function importFile(file: File) {
    const data = new FormData(); data.append("file", file);
    setStatus("Importing…");
    try {
      const r = await request("/events/import", data);
      setStatus(`Added ${r.added} event(s)` + (r.already_there ? `, ${r.already_there} already here` : "") +
        (r.simplified ? `. ${r.simplified} had a repeat rule Eshu can't follow, so only the first date was added.` : "."));
      reload();
    } catch (x) { setStatus((x as Error).message); }
  }

  return <div className="calendar-page">
    <div className="cal-toolbar">
      <h2>Calendar</h2>
      <div className="segmented" role="group" aria-label="View">
        <button aria-pressed={view === "month"} onClick={() => setView("month")}>Month</button>
        <button aria-pressed={view === "upcoming"} onClick={() => setView("upcoming")}>Upcoming</button>
      </div>
      <input type="search" placeholder="Search events" aria-label="Search events" value={query} onChange={(e) => setQuery(e.target.value)} />
      <button className="primary" onClick={() => setDraft({ date: view === "month" ? day : today })}>+ Add event</button>
    </div>
    {status && <p className="cal-status" role="status">{status}</p>}
    {!listing ? <div className="cal-body">
      <div className="cal-month">
        <div className="cal-nav">
          <button aria-label="Previous month" onClick={() => move(-1)}>‹</button>
          <b>{month.toLocaleDateString([], { month: "long", year: "numeric" })}</b>
          <button aria-label="Next month" onClick={() => move(1)}>›</button>
          <button onClick={goToday}>Today</button>
        </div>
        <div className="cal-grid">
          {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => <small key={d}>{d}</small>)}
          {cells.map((d) => { const date = iso(d), found = on(date); return (
            <button key={date} aria-label={`${longDay(date)}${found.length ? `, ${found.length} event(s)` : ""}`}
              className={["cal-day", d.getMonth() !== month.getMonth() && "dim", date === today && "today", date === day && "picked"].filter(Boolean).join(" ")}
              onClick={() => setDay(date)} onDoubleClick={() => setDraft({ date })}>
              <em>{d.getDate()}</em>
              {found.slice(0, 3).map((e) => <span key={`${e.id}-${e.at}`} style={{ borderLeftColor: tint(e.label) }}>{e.all_day ? "" : `${clock(e.at).replace(":00", "")} `}{e.title}</span>)}
              {found.length > 3 && <i>+{found.length - 3} more</i>}
              {found.length > 0 && <u aria-hidden="true">{found.slice(0, 3).map((e) => <s key={`${e.id}-${e.at}`} style={{ background: tint(e.label) }} />)}</u>}
            </button>); })}
        </div>
      </div>
      <aside className="cal-day-panel">
        <h3>{longDay(day)}</h3>
        {on(day).map((e) => <EventRow key={`${e.id}-${e.at}`} event={e} onOpen={() => setDraft({ event: e, date: day })} />)}
        {!on(day).length && <p className="system-muted">Nothing planned.</p>}
        <button onClick={() => setDraft({ date: day })}>+ Add on this day</button>
      </aside>
    </div> : <div className="cal-upcoming">
      {days.map(([date, found]) => <section key={date}>
        <h3>{date === today ? "Today · " : ""}{longDay(date)}{needle ? `, ${date.slice(0, 4)}` : ""}</h3>
        {found.map((e) => <EventRow key={`${e.id}-${e.at}`} event={e} onOpen={() => setDraft({ event: e, date })} />)}
      </section>)}
      {!days.length && <p className="system-muted">{needle ? "No events match." : "Nothing in the next 90 days."}</p>}
    </div>}
    <div className="cal-footer">
      <label>Usual reminder<select value={remind} onChange={(e) => { const value = +e.target.value; setRemind(value); request("/events/settings", { remind: value }).then(() => { setStatus("Saved"); reload(); }, (x) => setStatus(x.message)); }}>
        {!REMIND.some(([m]) => m === remind) && <option value={remind}>{remind} minutes before</option>}
        {REMIND.map(([m, text]) => <option key={m} value={m}>{text}</option>)}
      </select></label>
      <span className="cal-files">
        <button onClick={() => upload.current?.click()}>Import .ics</button>
        <a href="/api/events/export.ics" download>Export .ics</a>
      </span>
      <input ref={upload} type="file" accept=".ics,text/calendar" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void importFile(f); e.target.value = ""; }} />
    </div>
    {draft && <EventForm draft={draft} defaultRemind={remind} onClose={() => setDraft(null)}
      onSaved={(date) => { setDraft(null); setDay(date); setMonth(new Date(parse(date).getFullYear(), parse(date).getMonth(), 1)); setStatus(""); reload(); }} />}
  </div>;
}
