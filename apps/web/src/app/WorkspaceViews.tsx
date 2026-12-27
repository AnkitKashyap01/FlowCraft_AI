import { useEffect, useState } from "react";
import { api } from "./api";
import type { Session, Workspace } from "./api";
import { Dialog, Icon } from "./ui";
import { RecoveryActions } from "../features/executions/RecoveryActions";
import { errorMessage, fieldLabel } from "../features/workflows/types";
import type { WorkflowSummary } from "../features/workflows/types";
import type { components } from "../generated/api";

type Run = components["schemas"]["RunView"];
type RunPage = components["schemas"]["RunPage"];
type RunDetail = components["schemas"]["RunDetail"];

function duration(run: Run) {
  return run.started_at && run.finished_at ? Math.max(0, Date.parse(run.finished_at) - Date.parse(run.started_at)) : null;
}

function durationLabel(milliseconds: number | null) {
  if (milliseconds === null) return "—";
  return milliseconds < 1000 ? `${milliseconds} ms` : `${(milliseconds / 1000).toFixed(1)} s`;
}

export function WorkspaceRuns({ workspace, session, overview, onWorkflows }: {
  workspace: Workspace; session: Session; overview: boolean; onWorkflows: () => void;
}) {
  const [runs, setRuns] = useState<RunPage>();
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([]);
  const [workflowId, setWorkflowId] = useState("");
  const [status, setStatus] = useState("");
  const [since, setSince] = useState("");
  const [refresh, setRefresh] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState("");
  const [detail, setDetail] = useState<RunDetail>();
  const [detailError, setDetailError] = useState("");
  const [cancelBusy, setCancelBusy] = useState(false);
  const base = "/workspaces/" + encodeURIComponent(workspace.id);
  const path = base + "/runs?limit=25" + (workflowId ? "&workflow_id=" + encodeURIComponent(workflowId) : "");
  const runPath = base + "/runs/" + encodeURIComponent(selected);

  useEffect(() => {
    let active = true;
    api<WorkflowSummary[]>(base + "/workflows").then((items) => { if (active) setWorkflows(items); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [base]);
  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    async function load() {
      try {
        const items = await api<RunPage>(path);
        if (active) { setRuns(items); setError(""); }
      } catch (failure) {
        if (active) setError(errorMessage(failure));
      } finally {
        if (active) {
          setLoading(false);
          if (refresh) timer = window.setTimeout(load, 4000);
        }
      }
    }
    setLoading(true);
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [path, refresh]);
  useEffect(() => {
    if (!selected) return;
    let active = true;
    let timer: number | undefined;
    async function load() {
      try {
        const value = await api<RunDetail>(runPath);
        if (!active) return;
        setDetail(value);
        setDetailError("");
        if (value.status === "queued" || value.status === "running") timer = window.setTimeout(load, 2000);
      } catch (failure) {
        if (active) setDetailError(errorMessage(failure));
      }
    }
    setDetail(undefined);
    setDetailError("");
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [selected, runPath]);

  const items = runs?.items ?? [];
  const failures = items.filter((run) => run.status === "failed");
  const timed = items.map(duration).filter((value) => value !== null);
  const average = timed.length ? Math.round(timed.reduce((total, value) => total + value, 0) / timed.length) : null;
  const displayed = overview ? items.slice(0, 6) : items.filter((run) => (
    (!status || run.status === status) && (!since || Date.parse(run.created_at) >= new Date(since + "T00:00:00").getTime())
  ));
  const workflowName = (id: string) => workflows.find((workflow) => workflow.id === id)?.name ?? id;

  return <>
    <header className="page-heading"><div><h1>{overview ? "Overview" : "Executions"}</h1>
      <p>{overview ? "Review activity and recent runs in this workspace." : "Find workflow runs and inspect their results."}</p></div>
      {overview && <button onClick={onWorkflows}><Icon name="flow" /> View workflows</button>}
    </header>
    {error && <p className="notice" role="alert">{error}</p>}
    {overview && !loading && runs && <div className="metric-grid">
      {[["Recent executions", items.length], ["Failed", failures.length],
        ["Failure rate", items.length ? `${Math.round(failures.length / items.length * 100)}%` : "—"],
        ["Average run time", durationLabel(average)]].map(([label, value]) =>
        <div key={label} className="card metric"><span>{label}</span><strong>{value}</strong></div>)}
    </div>}
    <section className="card data-card">
      {overview ? <h2>Recent activity</h2> : <div className="list-toolbar">
        <label>Workflow<select value={workflowId} onChange={(event) => setWorkflowId(event.target.value)}>
          <option value="">All workflows</option>{workflows.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>Status<select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">All statuses</option>{["queued", "running", "succeeded", "failed", "cancelled"].map((item) =>
            <option key={item} value={item}>{fieldLabel(item)}</option>)}
        </select></label>
        <label>Started after<input aria-label="Started after" type="date" value={since} onChange={(event) => setSince(event.target.value)} /></label>
        <label className="inline-check"><input type="checkbox" checked={refresh} onChange={(event) => setRefresh(event.target.checked)} /> Auto-refresh</label>
      </div>}
      {loading ? <p role="status" className="empty-state">Loading executions…</p> : !displayed.length
        ? <p className="empty-state">{items.length ? "No loaded executions match these filters." : "No executions yet."}</p>
        : <div className="table-wrap"><table><thead><tr><th>Status</th><th>Workflow</th><th>Started</th><th>Duration</th><th>Trigger</th><th>Execution ID</th></tr></thead>
          <tbody>{displayed.map((run) => <tr key={run.id}>
            <td><span className={`status-pill status-${run.status}`}>{fieldLabel(run.status)}</span></td>
            <td><button className="text-button table-link" onClick={() => setSelected(run.id)}>{workflowName(run.workflow_id)}</button></td>
            <td>{new Date(run.started_at ?? run.created_at).toLocaleString()}</td><td>{durationLabel(duration(run))}</td>
            <td>{fieldLabel(run.trigger_kind)}</td><td><code title={run.id}>{run.id.slice(0, 8)}</code></td>
          </tr>)}</tbody></table></div>}
      {!overview && !loading && runs?.next_cursor && <button className="secondary load-more" onClick={async () => {
        try {
          const page = await api<RunPage>(path + "&cursor=" + encodeURIComponent(runs.next_cursor!));
          setRuns((current) => current && ({ items: [...current.items, ...page.items.filter((item) =>
            !current.items.some((existing) => existing.id === item.id))], next_cursor: page.next_cursor }));
        } catch (failure) { setError(errorMessage(failure)); }
      }}>Load older executions</button>}
    </section>
    {selected && <Dialog title="Execution details" onClose={() => setSelected("")}>
      <div className="dialog-body">
        {detailError && <p className="notice" role="alert">{detailError}</p>}
        {detail ? <><p><strong>{workflowName(detail.workflow_id)}</strong> · {fieldLabel(detail.status)}</p>
          {detail.error && <p className="notice">{String(detail.error.message ?? "Execution failed.")}</p>}
          {workspace.role !== "viewer" && !workflows.find((workflow) => workflow.id === detail.workflow_id)?.archived &&
            <RecoveryActions detail={detail} busy={cancelBusy} onDebug={() => {
              const url = new URL("/", window.location.origin);
              url.searchParams.set("workspace", workspace.id);
              url.searchParams.set("workflow", detail.workflow_id);
              url.searchParams.set("replay", detail.id);
              url.hash = "/workflows";
              window.location.assign(url);
            }} onRetry={async (revision) => {
              setCancelBusy(true);
              setDetailError("");
              try {
                const run = await api<Run>(runPath + "/retry", {
                  method: "POST", csrf: session.csrf_token, body: { revision },
                });
                setRuns((current) => current && ({ ...current, items: [run, ...current.items] }));
                setSelected(run.id);
              } catch (failure) { setDetailError(errorMessage(failure)); }
              finally { setCancelBusy(false); }
            }} />}
          {workspace.role !== "viewer" && (detail.status === "running" || detail.status === "queued") &&
            <button className="secondary" disabled={cancelBusy || detail.cancel_requested} onClick={async () => {
              setCancelBusy(true);
              try {
                const updated = await api<Run>(runPath + "/cancel", { method: "POST", csrf: session.csrf_token });
                setDetail((current) => current && ({ ...current, ...updated }));
              } catch (failure) { setDetailError(errorMessage(failure)); }
              finally { setCancelBusy(false); }
            }}>Cancel execution</button>}
          {detail.nodes.map((node) => <details className="run-node" key={node.node_id}>
            <summary>{node.node_id} · {fieldLabel(node.status)}</summary>
            {(node.data != null || node.error) && <pre>{JSON.stringify(node.error ?? node.data, null, 2)}</pre>}
          </details>)}
        </> : !detailError && <p role="status">Loading execution…</p>}
      </div>
    </Dialog>}
  </>;
}

type Variable = { key: string; value: string };

export function WorkspaceVariables({ workspace }: { workspace: Workspace }) {
  const storageKey = "flowcraft.variables." + workspace.id;
  const [rows, setRows] = useState<Variable[]>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
      return Array.isArray(saved) ? saved.filter((row): row is Variable => typeof row?.key === "string" && typeof row?.value === "string") : [];
    } catch { return []; }
  });
  const [editing, setEditing] = useState<Variable>();
  const [error, setError] = useState("");
  const canEdit = workspace.role !== "viewer";
  function save(items: Variable[]) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(items));
      setRows(items);
      setError("");
      return true;
    } catch {
      setError("Could not store variables in this browser.");
      return false;
    }
  }
  return <>
    <header className="page-heading"><div><h1>Variables</h1>
      <p>Keep non-sensitive values for reference. These values are saved in this browser and are unavailable to workflows.</p></div>
      {canEdit && <button onClick={() => setEditing({ key: "", value: "" })}><Icon name="plus" /> Add variable</button>}
    </header>
    {error && <p className="notice" role="alert">{error}</p>}
    <section className="card data-card">{rows.length ? <div className="table-wrap"><table>
      <thead><tr><th>Key</th><th>Value</th>{canEdit && <th>Actions</th>}</tr></thead>
      <tbody>{rows.map((row) => <tr key={row.key}><td><code>{row.key}</code></td><td>{row.value}</td>{canEdit && <td className="table-actions">
        <button className="text-button" onClick={() => setEditing(row)}>Edit</button>
        <button className="text-button" onClick={() => {
          if (window.confirm(`Delete variable "${row.key}"?`)) save(rows.filter((item) => item.key !== row.key));
        }}>Delete</button>
      </td>}</tr>)}</tbody></table></div> : <p className="empty-state">No variables saved in this browser.</p>}</section>
    {editing && <Dialog title={editing.key ? "Edit variable" : "Add variable"} onClose={() => setEditing(undefined)}>
      <form className="dialog-body stack" onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const key = String(data.get("key")).trim();
        if (rows.some((row) => row.key === key && row.key !== editing.key)) {
          setError("A variable with that key already exists.");
          return;
        }
        if (save([...rows.filter((row) => row.key !== editing.key), { key, value: String(data.get("value")) }])) setEditing(undefined);
      }}>
        {error && <p className="notice" role="alert">{error}</p>}
        <label>Key<input name="key" defaultValue={editing.key} required pattern="[A-Za-z_][A-Za-z0-9_]*" maxLength={100} /></label>
        <label>Value<input name="value" defaultValue={editing.value} maxLength={1000} /></label>
        <button>Save variable</button>
      </form>
    </Dialog>}
  </>;
}
