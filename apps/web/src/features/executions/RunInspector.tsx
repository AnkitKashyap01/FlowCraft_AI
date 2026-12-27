import { useEffect, useState } from "react";
import { api } from "../../app/api";
import type { Role, Session } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage, fieldLabel } from "../workflows/types";
import type { Workflow, WorkflowVersion } from "../workflows/types";
import "./executions.css";

type Schemas = components["schemas"];
type Run = Schemas["RunView"];
type RunDetail = Schemas["RunDetail"];
type RunPage = Schemas["RunPage"];
type RunEvents = Schemas["EventPage"];
type Event = Schemas["EventView"];
type Trigger = Schemas["TriggerView"];

const inProgress = (status: string) => status === "queued" || status === "running";

export function RunInspector({ workflow, path, workspacePath, session, role, versions, dirty, ready }: {
  workflow: Workflow;
  path: string;
  workspacePath: string;
  session: Session;
  role: Role;
  versions: WorkflowVersion[];
  dirty: boolean;
  ready: boolean;
}) {
  const [sample, setSample] = useState("");
  const [error, setError] = useState("");
  const [runs, setRuns] = useState<Run[]>([]);
  const [cursor, setCursor] = useState<string | null>();
  const [selected, setSelected] = useState("");
  const [detail, setDetail] = useState<RunDetail>();
  const [events, setEvents] = useState<Event[]>([]);
  const [trigger, setTrigger] = useState<Trigger | null>(null);
  const [busy, setBusy] = useState(false);
  const latest = versions[0];
  const listUrl = workspacePath + "/runs?workflow_id=" + encodeURIComponent(workflow.id);
  const runUrl = workspacePath + "/runs/" + encodeURIComponent(selected);

  useEffect(() => {
    let active = true;
    api<RunPage>(listUrl).then((page) => {
      if (active) { setRuns(page.items); setCursor(page.next_cursor); }
    }).catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [listUrl]);

  useEffect(() => {
    let active = true;
    api<Trigger | null>(path + "/trigger").then((value) => {
      if (active) setTrigger(value);
    }).catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [path, latest?.id]);

  useEffect(() => {
    if (!selected) return;
    let active = true;
    let timer: number | undefined;
    let after = 0;
    const poll = async () => {
      try {
        const next = await api<RunDetail>(runUrl);
        const page = await api<RunEvents>(runUrl + "/events?after=" + after);
        if (!active) return;
        setDetail(next);
        setRuns((items) => items.map((item) => item.id === next.id ? next : item));
        setEvents((items) => [...items, ...page.items]);
        if (page.next_cursor) after = page.next_cursor;
        if (inProgress(next.status) || page.items.length === 50) timer = window.setTimeout(poll, 1000);
      } catch (failure) {
        if (active) {
          setError(errorMessage(failure));
          timer = window.setTimeout(poll, 2500);
        }
      }
    };
    void poll();
    return () => { active = false; window.clearTimeout(timer); };
  }, [runUrl, selected]);

  function select(id: string) {
    if (id === selected) return;
    setSelected(id);
    setDetail(undefined);
    setEvents([]);
  }

  async function action(call: () => Promise<void>) {
    setError("");
    setBusy(true);
    try { await call(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  function start(mode: "draft" | "published") {
    return action(async () => {
      let input: unknown;
      try { input = sample.trim() ? JSON.parse(sample) : null; }
      catch { throw new Error("Enter valid JSON for the test input."); }
      const run = await api<Run>(path + "/runs", {
        method: "POST", csrf: session.csrf_token,
        body: { mode, expected_revision: mode === "draft" ? workflow.revision : latest.revision, input },
      });
      setRuns((items) => [run, ...items]);
      select(run.id);
    });
  }

  return <section className="run-inspector">
    <h3>Runs</h3>
    {error && <p role="alert" className="notice">{error}</p>}
    {trigger && trigger.kind !== "manual_trigger" && <div className="trigger-actions">
      <span>{fieldLabel(trigger.kind)} {trigger.enabled ? "enabled" : "paused"}</span>
      {trigger.kind === "webhook_trigger" && <code>/api/v1/hooks/{trigger.id}</code>}
      {trigger.enabled && trigger.next_at && <span>Next run {new Date(trigger.next_at).toLocaleString()}</span>}
      {role === "owner" && <button className="secondary" disabled={busy || workflow.archived}
        onClick={() => action(async () => setTrigger(await api<Trigger>(path + "/trigger", {
          method: "PUT", csrf: session.csrf_token, body: { enabled: !trigger.enabled },
        })))}>{trigger.enabled ? "Pause trigger" : "Enable trigger"}</button>}
    </div>}
    {role !== "viewer" && !workflow.archived && <div className="run-controls">
      <label>Test input<textarea value={sample} onChange={(event) => setSample(event.target.value)}
        rows={3} spellCheck={false} placeholder='{"example": true}' /></label>
      <div className="editor-actions">
        <button disabled={busy || dirty || !ready} onClick={() => start("draft")}>Test saved draft</button>
        <button className="secondary" disabled={busy || !latest} onClick={() => start("published")}>Run published version</button>
      </div>
    </div>}
    {runs.length ? <ul className="run-list">{runs.map((run) => <li key={run.id}>
      <button className="text-button" onClick={() => select(run.id)}>
        {fieldLabel(run.mode)} run · Revision {run.revision}
      </button>
      <time dateTime={run.created_at}>{new Date(run.created_at).toLocaleString()}</time>
      <span className="role">{fieldLabel(run.status)}</span>
    </li>)}</ul> : <p>No runs for this workflow.</p>}
    {cursor && <button className="secondary" disabled={busy} onClick={() => action(async () => {
      const next = await api<RunPage>(listUrl + "&cursor=" + encodeURIComponent(cursor));
      setRuns((items) => [...items, ...next.items.filter((item) => !items.some((old) => old.id === item.id))]);
      setCursor(next.next_cursor);
    })}>Load older runs</button>}
    {detail && <section className="run-detail">
      <h4>Run details</h4>
      <p role="status">Run status {fieldLabel(detail.status)}</p>
      {detail.error && <p role="alert">{String(detail.error.message)}</p>}
      {role !== "viewer" && inProgress(detail.status) && <button className="secondary"
        disabled={busy || detail.cancel_requested} onClick={() => action(async () => {
          const updated = await api<Run>(runUrl + "/cancel", { method: "POST", csrf: session.csrf_token });
          setDetail({ ...detail, ...updated });
        })}>Cancel run</button>}
      {detail.nodes.map((node) => <details className="run-node" key={node.node_id}>
        <summary>{node.node_id} · {fieldLabel(node.status)}{node.port ? " · " + node.port : ""}</summary>
        {node.error && <p>{String(node.error.message)}</p>}
        {node.data != null && <pre>{JSON.stringify(node.data, null, 2)}</pre>}
      </details>)}
      <ol className="run-events">{events.map((event) =>
        <li key={event.sequence}>{fieldLabel(event.kind)}{event.node_id ? " · " + event.node_id : ""}</li>)}</ol>
    </section>}
  </section>;
}
