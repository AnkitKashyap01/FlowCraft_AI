import { useEffect, useEffectEvent, useState } from "react";
import { api } from "../../app/api";
import type { Role, Session } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage, fieldLabel } from "../workflows/types";
import type { Workflow, WorkflowVersion } from "../workflows/types";
import type { NodeResult } from "../workflows/NodeData";
import { RecoveryActions } from "./RecoveryActions";
import "./executions.css";

type Schemas = components["schemas"];
type Run = Schemas["RunView"];
type RunDetail = Schemas["RunDetail"];
type RunPage = Schemas["RunPage"];
type RunEvents = Schemas["EventPage"];
type Event = Schemas["EventView"];
type Trigger = Schemas["TriggerView"];

const inProgress = (status: string) => status === "queued" || status === "running";

export function RunInspector({ workflow, path, workspacePath, session, role, versions, dirty, ready,
  request, onRunStatus, onRunDetail, onFocusNode, nodeLabels, history, expanded, onToggle, onPrepareReplay }: {
  workflow: Workflow;
  path: string;
  workspacePath: string;
  session: Session;
  role: Role;
  versions: WorkflowVersion[];
  dirty: boolean;
  ready: boolean;
  request?: { target?: string };
  onRunStatus: (status: string) => void;
  onRunDetail: (detail: RunDetail | undefined) => void;
  onFocusNode: (id: string, revision: number) => boolean;
  nodeLabels: Record<string, string>;
  history: boolean;
  expanded: boolean;
  onToggle: () => void;
  onPrepareReplay: () => void;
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
  const [replaySource, setReplaySource] = useState("");
  const [replayInputLocked, setReplayInputLocked] = useState(false);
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
        onRunStatus(next.status);
        onRunDetail(next);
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
  }, [runUrl, selected, onRunStatus, onRunDetail]);

  function select(id: string) {
    if (id === selected) return;
    setSelected(id);
    setDetail(undefined);
    setEvents([]);
    onRunDetail(undefined);
    onRunStatus("");
  }

  async function action(call: () => Promise<void>) {
    setError("");
    setBusy(true);
    try { await call(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  function start(mode: "draft" | "published", target?: string) {
    return action(async () => {
      let input: unknown;
      try { input = sample.trim() ? JSON.parse(sample) : null; }
      catch { throw new Error("Enter valid JSON for the test input."); }
      const run = await api<Run>(path + "/runs", {
        method: "POST", csrf: session.csrf_token,
        body: { mode, expected_revision: mode === "draft" ? workflow.revision : latest.revision, input,
          target_node_id: target, replay_of_run_id: mode === "draft" ? replaySource || undefined : undefined },
      });
      setRuns((items) => [run, ...items]);
      select(run.id);
      onRunStatus(run.status);
    });
  }
  function prepareReplay(source: RunDetail) {
    if (!source.replay_available || source.workflow_id !== workflow.id) return;
    setReplaySource(source.id);
    setReplayInputLocked(source.trigger_kind !== "manual_trigger");
    setSample(JSON.stringify(source.replay_input ?? null, null, 2));
    onPrepareReplay();
  }

  const prepareLinkedReplay = useEffectEvent(async (id: string) => {
    await action(async () => {
      const source = await api<RunDetail>(workspacePath + "/runs/" + encodeURIComponent(id));
      if (!source.replay_available || source.workflow_id !== workflow.id) throw new Error("Saved data is unavailable for this workflow.");
      prepareReplay(source);
    });
  });
  useEffect(() => {
    const url = new URL(window.location.href);
    const id = url.searchParams.get("replay");
    if (!id) return;
    url.searchParams.delete("replay");
    window.history.replaceState(null, "", url);
    void prepareLinkedReplay(id);
  }, [workflow.id]);
  const executeRequestedRun = useEffectEvent(() => {
    if (request && !busy && !inProgress(detail?.status ?? "") && !dirty && (ready || request.target) &&
      role !== "viewer" && !workflow.archived) void start("draft", request.target);
  });
  useEffect(() => { if (request) executeRequestedRun(); }, [request]);

  function selectEventNode(node: NodeResult) {
    if (detail && !onFocusNode(node.agent_node_id ?? node.node_id, detail.revision)) {
      const card = document.getElementById("run-node-" + node.node_id) as HTMLDetailsElement | null;
      if (card) { card.open = true; card.scrollIntoView({ block: "nearest" }); }
    }
  }

  return <section className={"run-inspector" + (history ? "" : " canvas-run-inspector")}>
    <header className="run-header"><h3>{history ? "Runs" : "Run activity"}</h3>
      {!history && detail && <span className={`status-pill status-${detail.status}`} aria-live="polite">{fieldLabel(detail.status)}</span>}
      {!history && <button type="button" className="secondary" aria-expanded={expanded}
        onClick={onToggle}>{expanded ? "Hide run activity" : "Show run activity"}</button>}
    </header>
    <div hidden={!history && !expanded}>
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
      {replaySource && <div className="replay-source">
        <p>Historical input loaded from run <code>{replaySource.slice(0, 8)}</code>. This preview is redacted. {replayInputLocked
          ? "The saved draft will use the original trigger data."
          : "The saved draft will use the original input unless you edit it."}</p>
        <button type="button" className="secondary" onClick={() => { setReplaySource(""); setReplayInputLocked(false); setSample(""); }}>Clear historical input</button>
      </div>}
      <label>Test input<textarea value={sample} readOnly={replayInputLocked}
        onChange={(event) => { setReplaySource(""); setSample(event.target.value); }}
        rows={3} spellCheck={false} placeholder='{"example": true}' /></label>
      <div className="editor-actions">
        <button disabled={busy || dirty || !ready || inProgress(detail?.status ?? "")} onClick={() => start("draft")}>Test saved draft</button>
        <button className="secondary" disabled={busy || !latest || Boolean(replaySource)} onClick={() => start("published")}>Run published version</button>
      </div>
    </div>}
    {runs.length ? <ul className="run-list">{runs.map((run) => <li key={run.id}>
      <button className="text-button" onClick={() => select(run.id)}>
        {run.retry_of_run_id ? "Retry" : run.replay_of_run_id ? "Historical replay" :
          run.target_node_id ? `Step test · ${nodeLabels[run.target_node_id] ?? run.target_node_id}` : fieldLabel(run.mode) + " run"} · Revision {run.revision}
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
      {(detail.retry_of_run_id || detail.replay_of_run_id) && <button type="button" className="text-button"
        onClick={() => select((detail.retry_of_run_id ?? detail.replay_of_run_id)!)}>Open source run</button>}
      {role !== "viewer" && !workflow.archived && <RecoveryActions detail={detail} busy={busy}
        onDebug={() => prepareReplay(detail)} onRetry={(revision) => action(async () => {
          const run = await api<Run>(runUrl + "/retry", { method: "POST", csrf: session.csrf_token,
            body: { revision, expected_revision: revision === "current" ? workflow.revision : undefined } });
          setRuns((items) => [run, ...items]);
          select(run.id);
          onRunStatus(run.status);
        })} />}
      {role !== "viewer" && inProgress(detail.status) && <button className="secondary"
        disabled={busy || detail.cancel_requested} onClick={() => action(async () => {
          const updated = await api<Run>(runUrl + "/cancel", { method: "POST", csrf: session.csrf_token });
          setDetail({ ...detail, ...updated });
        })}>Cancel run</button>}
      {detail.nodes.map((node) => <details className="run-node" key={node.node_id} id={"run-node-" + node.node_id}>
        <summary>{node.node_id} · {fieldLabel(node.status)}{node.port ? " · " + node.port : ""}</summary>
        {node.error && <p>{String(node.error.message)}</p>}
        {node.input_recorded && <><strong>Captured input</strong><pre>{JSON.stringify(node.input_data, null, 2)}</pre></>}
        {node.data != null && <pre>{JSON.stringify(node.data, null, 2)}</pre>}
      </details>)}
      <ol className="run-events">{events.map((event) => {
        const node = detail.nodes.find((item) => item.node_id === event.node_id);
        const title = fieldLabel(event.kind) + (event.node_id ? " · " + (nodeLabels[event.node_id] ?? event.node_id) : "");
        const operation = event.detail.operation;
        return <li key={event.sequence}>
          {node ? <button type="button" className="text-button" onClick={() => selectEventNode(node)}>{title}</button> : title}
          {typeof operation === "string" && <small> · {operation}</small>}
        </li>;
      })}</ol>
    </section>}
    </div>
  </section>;
}
