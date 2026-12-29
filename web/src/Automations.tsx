import { FormEvent, useEffect, useMemo, useState } from "react";

type Step = {
  type: "ai_summary" | "web_research" | "send_discord" | "create_note" | "create_task";
  prompt?: string;
  question?: string;
  project_id?: number | null;
  message?: string;
  title?: string;
  body?: string;
  text?: string;
  due?: string;
};
type TriggerConfig = { kind?: "daily" | "weekly" | "interval"; time?: string; timezone?: string; days?: number[]; minutes?: number; event?: string };
type Automation = {
  id: number; name: string; description: string; enabled: boolean; trigger_type: "schedule" | "event";
  trigger_config: TriggerConfig; steps: Step[]; approval_mode: "sensitive" | "always" | "never";
  next_run_at?: string | null; last_run_at?: string | null;
};
type Run = {
  id: number; automation_id: number; automation_name: string; trigger_type: string; trigger_payload: Record<string, unknown>;
  status: string; approval_required: boolean; attempts: number; step_results: { status: string; output?: string; error?: string }[];
  output: string; error: string; created_at: string; finished_at?: string | null;
  preview: { step: number; type: Step["type"]; fields: Record<string, string> }[]; steps: Step[];
};
type Task = { id: number; text: string; due: string; done: boolean };
type Project = { id: number; name: string };
type Draft = Omit<Automation, "id" | "next_run_at" | "last_run_at">;

async function request(path: string, method = "GET", body?: unknown) {
  const response = await fetch("/api" + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return response.json();
}

const stepNames: Record<Step["type"], string> = {
  ai_summary: "Ask the AI", web_research: "Research the web", send_discord: "Send me a Discord message",
  create_note: "Save a note", create_task: "Add a task",
};
const newStep = (type: Step["type"]): Step => ({
  ai_summary: { type, prompt: "" },
  web_research: { type, question: "" },
  send_discord: { type, message: "{{summary}}" },
  create_note: { type, title: "Automation report", body: "{{summary}}" },
  create_task: { type, text: "Review automation results", due: "" },
}[type]);
const approvalNames = { sensitive: "Before sending or saving", always: "Before starting, too", never: "Never" };

type Starter = { name: string; about: string; trigger: "schedule" | "event"; kind?: "daily" | "weekly"; time?: string; days?: number[]; event?: string; steps: Step[] };
const starters: Starter[] = [
  { name: "Morning briefing", about: "Your tasks and calendar, summed up each morning.", trigger: "schedule", kind: "daily", time: "08:00", steps: [
    { type: "ai_summary", prompt: "Write a short, friendly morning briefing. Today is {{today}}.\n\nOpen tasks:\n{{tasks}}\n\nEvents this week:\n{{events}}" },
    { type: "send_discord", message: "{{summary}}" }] },
  { name: "Weekly review", about: "A Friday recap saved as a note.", trigger: "schedule", kind: "weekly", time: "16:00", days: [4], steps: [
    { type: "ai_summary", prompt: "Write a weekly review and suggest three priorities for next week.\n\nOpen tasks:\n{{tasks}}\n\nCalendar:\n{{events}}" },
    { type: "create_note", title: "Weekly review", body: "{{summary}}" }] },
  { name: "Summarize new files", about: "When you add a file to the Brain, save a summary.", trigger: "event", event: "file_uploaded", steps: [
    { type: "ai_summary", prompt: "Summarize this new file in five bullet points." },
    { type: "create_note", title: "Summary of {{event.file_name}}", body: "{{summary}}" }] },
];
const weekdayNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const eventLabels: Record<string, string> = {
  file_uploaded: "A file is added to the Brain",
  document_uploaded: "A project document is uploaded",
  note_saved: "A note is saved",
  project_created: "A project is created",
  task_created: "A task is created",
  task_due: "A task becomes overdue or due today",
};

function humanTrigger(item: Automation) {
  if (item.trigger_type === "event") return eventLabels[item.trigger_config.event || ""] || "Event trigger";
  const config = item.trigger_config;
  if (config.kind === "interval") return `Every ${config.minutes} minutes`;
  if (config.kind === "weekly") return `Weekly · ${(config.days || []).map((day) => weekdayNames[day] || "").join(", ")} at ${config.time}`;
  return `Every day at ${config.time}`;
}

function when(value?: string | null) {
  if (!value) return "Not scheduled";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function statusLabel(status: string) {
  return status.split("_").join(" ").replace(/^./, (letter) => letter.toUpperCase());
}

export default function Automations() {
  const timezone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC", []);
  const [items, setItems] = useState<Automation[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [showBuilder, setShowBuilder] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [triggerType, setTriggerType] = useState<"schedule" | "event">("schedule");
  const [scheduleKind, setScheduleKind] = useState<"daily" | "weekly" | "interval">("daily");
  const [time, setTime] = useState("09:00");
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [minutes, setMinutes] = useState(60);
  const [eventType, setEventType] = useState("file_uploaded");
  const [approvalMode, setApprovalMode] = useState<"sensitive" | "always" | "never">("sensitive");
  const [steps, setSteps] = useState<Step[]>([newStep("ai_summary")]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskText, setTaskText] = useState("");
  const [taskDue, setTaskDue] = useState("");
  const [discordReady, setDiscordReady] = useState(true);
  const [activeView, setActiveView] = useState<"workflows" | "approvals" | "tasks" | "history">("workflows");

  async function refresh() {
    const [automationRows, runRows, projectRows, taskRows, setup] = await Promise.all([
      request("/automations"), request("/automations/runs?limit=60"), request("/projects"),
      request("/automations/tasks"), request("/automations/setup"),
    ]);
    setTasks(taskRows);
    setDiscordReady(setup.discord);
    setItems(automationRows);
    setRuns(runRows);
    setProjects(projectRows);
  }

  useEffect(() => {
    refresh().catch((reason) => setError(reason.message)).finally(() => setLoading(false));
    const timer = window.setInterval(() => { refresh().catch(() => undefined); }, 15000);
    return () => window.clearInterval(timer);
  }, []);

  function resetDraft() {
    setEditing(null); setName(""); setDescription(""); setEnabled(true); setTriggerType("schedule");
    setScheduleKind("daily"); setTime("09:00"); setDays([0, 1, 2, 3, 4]); setMinutes(60);
    setEventType("file_uploaded"); setApprovalMode("sensitive");
    setSteps([newStep("ai_summary")]);
  }

  function open(starter?: Starter) {
    resetDraft(); setError(""); setNotice("");
    if (starter) {
      setName(starter.name); setDescription(starter.about); setTriggerType(starter.trigger);
      setScheduleKind(starter.kind || "daily"); setTime(starter.time || "09:00"); setDays(starter.days || [0, 1, 2, 3, 4]);
      setEventType(starter.event || "file_uploaded"); setSteps(starter.steps.map((step) => ({ ...step })));
    }
    setActiveView("workflows"); setShowBuilder(true);
  }

  function edit(item: Automation) {
    setEditing(item.id); setName(item.name); setDescription(item.description); setEnabled(item.enabled);
    setTriggerType(item.trigger_type); setApprovalMode(item.approval_mode); setSteps(item.steps.map((step) => ({ ...step })));
    if (item.trigger_type === "event") setEventType(item.trigger_config.event || "file_uploaded");
    else {
      setScheduleKind(item.trigger_config.kind || "daily"); setTime(item.trigger_config.time || "09:00");
      setDays(item.trigger_config.days || [0, 1, 2, 3, 4]); setMinutes(item.trigger_config.minutes || 60);
    }
    setShowBuilder(true); setActiveView("workflows"); setNotice(""); setError("");
  }

  function triggerConfig(): TriggerConfig {
    if (triggerType === "event") return { event: eventType, timezone };
    if (scheduleKind === "interval") return { kind: scheduleKind, minutes };
    if (scheduleKind === "weekly") return { kind: scheduleKind, time, days, timezone };
    return { kind: "daily", time, timezone };
  }

  async function save(event: FormEvent) {
    event.preventDefault(); setSaving(true); setError(""); setNotice("");
    const payload: Draft = { name, description, enabled, trigger_type: triggerType, trigger_config: triggerConfig(), steps, approval_mode: approvalMode };
    try {
      const path = editing === null ? "/automations" : `/automations/${editing}`;
      await request(path, editing === null ? "POST" : "PATCH", payload);
      await refresh(); setNotice(editing === null ? "Automation created." : "Automation updated.");
      resetDraft(); setShowBuilder(false);
    } catch (reason) { setError((reason as Error).message); }
    finally { setSaving(false); }
  }

  async function toggle(item: Automation) {
    const payload: Draft = { name: item.name, description: item.description, enabled: !item.enabled,
      trigger_type: item.trigger_type, trigger_config: item.trigger_config, steps: item.steps, approval_mode: item.approval_mode };
    try { await request(`/automations/${item.id}`, "PATCH", payload); await refresh(); }
    catch (reason) { setError((reason as Error).message); }
  }

  async function runNow(item: Automation) {
    setError(""); setNotice("");
    try {
      const result = await request(`/automations/${item.id}/run`, "POST", {});
      await refresh(); setNotice(result.run?.status === "awaiting_approval" ? "Waiting for your approval. See the Approvals tab." : "Started. It will appear under Run history in a few seconds.");
    } catch (reason) { setError((reason as Error).message); }
  }

  async function remove(item: Automation) {
    if (!window.confirm(`Delete “${item.name}” and its execution history?`)) return;
    try { await request(`/automations/${item.id}`, "DELETE"); await refresh(); setNotice("Automation deleted."); }
    catch (reason) { setError((reason as Error).message); }
  }

  async function runAction(run: Run, action: "approve" | "reject" | "retry") {
    try { await request(`/automations/runs/${run.id}/${action}`, "POST", {}); await refresh(); setNotice(action === "approve" ? "Run approved and queued." : action === "reject" ? "Run rejected." : "Run queued for retry."); }
    catch (reason) { setError((reason as Error).message); }
  }

  function updateStep(index: number, patch: Partial<Step>) {
    setSteps((current) => current.map((step, at) => at === index ? { ...step, ...patch } : step));
  }
  function addStep(type: Step["type"]) {
    setSteps((current) => current.length >= 8 ? current : [...current, newStep(type)]);
  }
  function moveStep(from: number, to: number) {
    setSteps((current) => {
      if (to < 0 || to >= current.length) return current;
      const copy = [...current]; const [picked] = copy.splice(from, 1); copy.splice(to, 0, picked); return copy;
    });
  }
  async function taskAction(path: string, method: string, body?: unknown) {
    setError("");
    try { await request(`/automations/tasks${path}`, method, body); await refresh(); return true; }
    catch (reason) { setError((reason as Error).message); return false; }
  }

  const pending = runs.filter((run) => run.status === "awaiting_approval");
  const completed = runs.filter((run) => ["success", "failed", "rejected"].includes(run.status));

  return <div className="automation-center">
    <div className="automation-heading">
      <div><h2>Automations</h2>
        <p>Have Eshu do things on a schedule or when something changes. Eshu needs to be running; the tray icon is enough.</p></div>
      <button className="send" onClick={() => open()}>＋ New automation</button>
    </div>

    <div className="automation-tabs" role="tablist" aria-label="Automation views">
      {([ ["workflows", "Workflows"], ["approvals", `Approvals${pending.length ? ` (${pending.length})` : ""}`], ["tasks", "Tasks"], ["history", "Run history"] ] as const).map(([value, label]) =>
        <button key={value} role="tab" aria-selected={activeView === value} className={activeView === value ? "active" : ""} onClick={() => setActiveView(value)}>{label}</button>)}
    </div>

    {notice && <p className="automation-notice" role="status">{notice}</p>}
    {error && <p className="automation-error" role="alert">{error}</p>}

    {showBuilder && activeView === "workflows" && <form className="automation-builder" onSubmit={save}>
      <div className="automation-builder-head"><h3>{editing === null ? "New automation" : `Edit: ${name}`}</h3></div>
      <div className="automation-form-grid">
        <label>Automation name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Friday project review" required /></label>
        <label>Description<input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} placeholder="What should Eshu do?" /></label>
      </div>
      <div className="automation-form-grid">
        <label>Trigger<select value={triggerType} onChange={(e) => setTriggerType(e.target.value as "schedule" | "event")}><option value="schedule">Scheduled</option><option value="event">When an event happens</option></select></label>
        {triggerType === "schedule" ? <label>Schedule type<select value={scheduleKind} onChange={(e) => setScheduleKind(e.target.value as "daily" | "weekly" | "interval")}><option value="daily">Every day</option><option value="weekly">Selected weekdays</option><option value="interval">Repeat interval</option></select></label>
          : <label>When<select value={eventType} onChange={(e) => setEventType(e.target.value)}>{Object.entries(eventLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>}
      </div>
      {triggerType === "schedule" && <div className="automation-trigger-panel">
        {scheduleKind === "interval" ? <label>Repeat every (minutes)<input type="number" min={15} max={43200} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} /></label> : <>
          <label>Local time<input type="time" value={time} onChange={(e) => setTime(e.target.value)} /></label>
          <div className="automation-days"><span>Time zone: {timezone}</span>{scheduleKind === "weekly" && <div>{weekdayNames.map((day, index) => <label key={day}><input type="checkbox" checked={days.includes(index)} onChange={(e) => setDays((current) => e.target.checked ? [...current, index].sort() : current.filter((value) => value !== index))} />{day}</label>)}</div>}</div>
        </>}
      </div>}
      <div className="automation-quick-steps">
        <div><h4>Steps</h4><p>They run from top to bottom. <code>{"{{summary}}"}</code> is replaced with the answer from an earlier AI or research step.</p></div>
        {steps.map((step, index) => <div className="automation-node" key={index}>
          <div className="automation-node-top"><span className="automation-step-number">{index + 1}</span>
            <select aria-label={`Step ${index + 1} action`} value={step.type} onChange={(e) => updateStep(index, newStep(e.target.value as Step["type"]))}>
              {Object.entries(stepNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
            <button type="button" className="automation-icon-button" title="Move step up" disabled={index === 0} onClick={() => moveStep(index, index - 1)}>↑</button>
            <button type="button" className="automation-icon-button" title="Move step down" disabled={index === steps.length - 1} onClick={() => moveStep(index, index + 1)}>↓</button>
            <button type="button" className="automation-icon-button danger" title="Remove step" disabled={steps.length === 1} onClick={() => setSteps((current) => current.filter((_, at) => at !== index))}>×</button>
          </div>
          {step.type === "ai_summary" && <><label>What should the AI do?<textarea rows={3} required maxLength={1000} value={step.prompt || ""} placeholder="Summarize my notes about the garden project" onChange={(e) => updateStep(index, { prompt: e.target.value })} />
            <small>You can use {"{{tasks}}, {{events}} and {{today}}"}.{triggerType === "event" ? " The item that started the run is handed to the AI automatically." : ""}</small></label>
            <label>Look in<select value={step.project_id || ""} onChange={(e) => updateStep(index, { project_id: e.target.value ? Number(e.target.value) : null })}><option value="">Everything in my Brain and memory</option>{projects.map((project) => <option key={project.id} value={project.id}>Project: {project.name}</option>)}</select></label></>}
          {step.type === "web_research" && <label>Research question<textarea rows={2} required maxLength={1000} value={step.question || ""} onChange={(e) => updateStep(index, { question: e.target.value })} /></label>}
          {step.type === "send_discord" && <><label>Message<textarea rows={2} required maxLength={1800} value={step.message || ""} onChange={(e) => updateStep(index, { message: e.target.value })} /></label>
            {!discordReady && <p className="automation-error">Discord isn't set up yet, so this step will fail. Add your bot in Settings, then Discord.</p>}</>}
          {step.type === "create_note" && <><label>Note title<input required value={step.title || ""} onChange={(e) => updateStep(index, { title: e.target.value })} /></label><label>Note body<textarea rows={2} required value={step.body || ""} onChange={(e) => updateStep(index, { body: e.target.value })} /></label></>}
          {step.type === "create_task" && <><label>Task<input required value={step.text || ""} onChange={(e) => updateStep(index, { text: e.target.value })} /></label><label>Due date (optional)<input type="date" value={step.due || ""} onChange={(e) => updateStep(index, { due: e.target.value })} /></label></>}
        </div>)}
        {steps.length < 8 && <div className="automation-add-step"><select aria-label="Add a step" value="" onChange={(e) => { if (e.target.value) addStep(e.target.value as Step["type"]); }}>
          <option value="">＋ Add a step…</option>{Object.entries(stepNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></div>}
      </div>
      <label className="automation-approval-label">Ask me first<select value={approvalMode} onChange={(e) => setApprovalMode(e.target.value as Draft["approval_mode"])}>
        <option value="sensitive">Before sending or saving (recommended)</option><option value="always">Before starting, and before sending or saving</option><option value="never">Never, just do it</option>
      </select></label>
      <label className="automation-enabled"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Turned on</label>
      <div className="automation-form-actions"><button type="button" onClick={() => { resetDraft(); setShowBuilder(false); }}>Cancel</button><button className="send" disabled={saving || !name.trim() || steps.length === 0}>{saving ? "Saving…" : editing === null ? "Create automation" : "Save changes"}</button></div>
    </form>}

    {activeView === "workflows" && <section className="automation-list">
      {loading ? <p>Loading automations…</p> : items.length === 0 ? !showBuilder && <div className="automation-empty"><h3>No automations yet</h3><p>Start with one of these, or make your own.</p></div> : items.map((item) => <article className="automation-card" key={item.id}>
        <div className="automation-card-top"><div><h3>{item.name}</h3><p>{item.description || humanTrigger(item)}</p></div><span className={`automation-state ${item.enabled ? "on" : "off"}`}>{item.enabled ? "On" : "Off"}</span></div>
        <div className="automation-card-meta"><span><b>Trigger</b>{humanTrigger(item)}</span><span><b>Next run</b>{item.trigger_type === "event" ? "When event occurs" : when(item.next_run_at)}</span><span><b>Steps</b>{item.steps.length}</span><span><b>Asks first</b>{approvalNames[item.approval_mode]}</span></div>
        <div className="automation-card-actions"><button onClick={() => runNow(item)}>▶ Run now</button><button onClick={() => edit(item)}>Edit</button><button onClick={() => toggle(item)}>{item.enabled ? "Turn off" : "Turn on"}</button><button className="danger" onClick={() => remove(item)}>Delete</button></div>
      </article>)}
      {!loading && !showBuilder && <div className="automation-starters">{starters.map((starter) =>
        <button key={starter.name} onClick={() => open(starter)}><b>{starter.name}</b><span>{starter.about}</span></button>)}</div>}
    </section>}

    {activeView === "approvals" && <section className="automation-list">
      {pending.length === 0 ? <div className="automation-empty"><span>✓</span><h3>Nothing waiting for approval</h3><p>Before Eshu sends or saves anything, you can check it here.</p></div> : pending.map((run) => <article className="automation-card" key={run.id}>
        <div className="automation-card-top"><div><h3>{run.automation_name}</h3><p>Triggered by {run.trigger_type}. Created {when(run.created_at)}.</p></div><span className="automation-state waiting">Approval needed</span></div>
        {run.preview.length > 0 ? run.preview.map((item) => <div className="automation-preview" key={item.step}>
          <b>Step {item.step}: {stepNames[item.type]}</b>
          {Object.entries(item.fields).map(([label, value]) => <div key={label}><span>{label}</span><pre>{value}</pre></div>)}
        </div>) : <p>Not started yet. Steps: {run.steps.map((step) => stepNames[step.type]).join(", ")}.</p>}
        <div className="automation-card-actions"><button className="send" onClick={() => runAction(run, "approve")}>{run.preview.length ? "Approve" : "Start"}</button><button onClick={() => runAction(run, "reject")}>Reject</button></div>
      </article>)}
    </section>}

    {activeView === "tasks" && <section className="automation-list">
      <form className="automation-task-add" onSubmit={async (e) => { e.preventDefault(); if (await taskAction("", "POST", { text: taskText, due: taskDue })) { setTaskText(""); setTaskDue(""); } }}>
        <input aria-label="New task" value={taskText} maxLength={240} placeholder="Add a task" onChange={(e) => setTaskText(e.target.value)} />
        <input aria-label="Due date" type="date" value={taskDue} onChange={(e) => setTaskDue(e.target.value)} />
        <button className="send" disabled={!taskText.trim()}>Add</button>
      </form>
      {tasks.length === 0 ? <div className="automation-empty"><h3>No tasks</h3><p>Tasks from automations and from Discord show up here.</p></div> : tasks.map((task) => <div className={`automation-task ${task.done ? "done" : ""}`} key={task.id}>
        <label><input type="checkbox" checked={task.done} onChange={(e) => void taskAction(`/${task.id}`, "POST", { done: e.target.checked })} /><span>{task.text}</span></label>
        {task.due && <small>due {task.due}</small>}
        <button type="button" className="automation-icon-button danger" title="Delete task" onClick={() => void taskAction(`/${task.id}`, "DELETE")}>×</button>
      </div>)}
    </section>}

    {activeView === "history" && <section className="automation-list">
      {runs.length === 0 ? <div className="automation-empty"><span>◷</span><h3>No run history yet</h3><p>Automation attempts and their results will appear here.</p></div> : runs.map((run) => <article className="automation-card run-card" key={run.id}>
        <div className="automation-card-top"><div><h3>{run.automation_name}</h3><p>{run.trigger_type} · {when(run.created_at)} · {run.attempts} attempt(s)</p></div><span className={`automation-state ${run.status === "success" ? "on" : run.status === "failed" ? "off" : run.status === "awaiting_approval" ? "waiting" : ""}`}>{statusLabel(run.status)}</span></div>
        {run.output && <p className="automation-run-output">{run.output}</p>}{run.error && <p className="automation-error">{run.error}</p>}
        <details><summary>Step results</summary>{run.step_results.map((step, index) => <p key={index}><b>Step {index + 1} · {statusLabel(step.status)}</b> {step.output || step.error}</p>)}</details>
        {run.status === "failed" && run.attempts < 3 && <div className="automation-card-actions"><button onClick={() => runAction(run, "retry")}>↻ Retry failed steps</button></div>}
      </article>)}
    </section>}

  </div>;
}
