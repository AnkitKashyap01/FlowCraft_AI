import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../../app/api";
import type { Session, Workspace } from "../../app/api";
import { Dialog, Icon } from "../../app/ui";
import { Editor } from "./Editor";
import { errorMessage } from "./types";
import type { Graph, Operation, Workflow, WorkflowSummary } from "./types";
import { downloadWorkflow } from "./workflow-file";
import "./workflows.css";

const starters: { name: string; category: string; description: string; graph: Graph }[] = [
  { name: "Manual data transformation", category: "Data", description: "Run on demand and map the input into a new field.",
    graph: { schema_version: 1, nodes: [{ id: "start", type: "manual_trigger", version: 1, config: {}, disabled: false },
      { id: "transform", type: "set_fields", version: 1, disabled: false, config: { fields: { received: { $ref: "start.payload" } } } }],
      edges: [{ from: "start", to: "transform", port: "main" }] } },
  { name: "Daily schedule", category: "Triggers", description: "Start a workflow at 9:00 a.m. UTC every day.",
    graph: { schema_version: 1, nodes: [{ id: "schedule", type: "schedule_trigger", version: 1, disabled: false, config: { cron: "0 9 * * *", timezone: "UTC" } }] } },
  { name: "Webhook receiver", category: "Triggers", description: "Start a workflow when an HTTP request reaches its webhook.",
    graph: { schema_version: 1, nodes: [{ id: "webhook", type: "webhook_trigger", version: 1, config: {}, disabled: false }] } },
];

export function WorkflowPanel({ session, workspace, templates, createRequest, onEditorOpen }: {
  session: Session; workspace: Workspace; templates: boolean; createRequest: number;
  onEditorOpen: (open: boolean) => void;
}) {
  const [items, setItems] = useState<WorkflowSummary[]>([]);
  const [operations, setOperations] = useState<Operation[]>([]);
  const [opened, setOpened] = useState<Workflow>();
  const [startWithBuilder, setStartWithBuilder] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState("recent");
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(10);
  const [createOpen, setCreateOpen] = useState(Boolean(createRequest));
  const [preview, setPreview] = useState<typeof starters[number]>();
  const [rowMenu, setRowMenu] = useState("");
  const [rename, setRename] = useState<WorkflowSummary>();
  const base = "/workspaces/" + encodeURIComponent(workspace.id) + "/workflows";
  const canEdit = workspace.role !== "viewer";
  const editorOpen = Boolean(opened);

  useEffect(() => {
    onEditorOpen(editorOpen);
    return () => onEditorOpen(false);
  }, [editorOpen, onEditorOpen]);

  useEffect(() => {
    if (createRequest) {
      setCreateOpen(true);
      setOpened(undefined);
    }
  }, [createRequest]);

  useEffect(() => {
    let active = true;
    const workflowId = new URLSearchParams(window.location.search).get("workflow");
    Promise.all([api<WorkflowSummary[]>(base), api<Operation[]>("/catalog/operations")])
      .then(async ([workflows, manifests]) => {
        if (active) {
          setItems(workflows);
          setOperations(manifests);
        }
        if (active && workflowId) {
          const workflow = await api<Workflow>(base + "/" + encodeURIComponent(workflowId));
          if (active) setOpened(workflow);
        }
      })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [base]);

  function saveItem(workflow: Workflow) {
    setItems((current) => [workflow, ...current.filter((item) => item.id !== workflow.id)]);
  }

  function showWorkflow(workflow?: Workflow) {
    const url = new URL(window.location.href);
    if (workflow) {
      url.searchParams.set("workspace", workspace.id);
      url.searchParams.set("workflow", workflow.id);
    } else url.searchParams.delete("workflow");
    window.history.replaceState(null, "", url);
    setOpened(workflow);
  }

  async function open(id: string) {
    setBusy(true);
    setError("");
    try {
      setStartWithBuilder(false);
      showWorkflow(await api<Workflow>(base + "/" + encodeURIComponent(id)));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function createDraft(name: string, graph?: Graph, withBuilder = false) {
    setBusy(true);
    setError("");
    try {
      const workflow = await api<Workflow>(base, {
        method: "POST",
        body: { name, graph },
        csrf: session.csrf_token,
      });
      setStartWithBuilder(withBuilder);
      saveItem(workflow);
      setCreateOpen(false);
      setPreview(undefined);
      showWorkflow(workflow);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const name = String(form.get("workflow_name") ?? "").trim();
    if (name) void createDraft(name);
  }

  async function rowAction(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setRowMenu("");
    try { await action(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  if (opened) return <Editor key={opened.id}
    workflow={opened} startWithBuilder={startWithBuilder} base={base} session={session} role={workspace.role}
    operations={operations} onUpdate={saveItem} onClose={() => showWorkflow(undefined)}
    onDuplicate={(workflow) => { setStartWithBuilder(false); saveItem(workflow); showWorkflow(workflow); }} />;

  if (templates) return <>
    <header className="page-heading"><div><h1>Templates</h1><p>Start from a working graph and adapt it in the editor.</p></div></header>
    <div className="list-toolbar template-filters">
      <label>Search templates<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <label>Category<select value={filter} onChange={(event) => setFilter(event.target.value)}>
        <option value="all">All categories</option><option>Data</option><option>Triggers</option>
      </select></label>
    </div>
    <div className="template-grid">{starters.filter((item) => (filter === "all" || item.category === filter) &&
      (item.name + " " + item.description).toLowerCase().includes(query.trim().toLowerCase())).map((item) => <article className="card template-card" key={item.name}>
      <span className="feature-icon"><Icon name={item.category === "Data" ? "code" : "bolt"} size={23} /></span>
      <span className="role">{item.category}</span><h2>{item.name}</h2><p>{item.description}</p>
      <button className="secondary" onClick={() => setPreview(item)}>Preview template <Icon name="chevron" size={15} /></button>
    </article>)}</div>
    {!starters.some((item) => (filter === "all" || item.category === filter) &&
      (item.name + " " + item.description).toLowerCase().includes(query.trim().toLowerCase())) && <p className="empty-state">No matching templates.</p>}
    {preview && <Dialog title={preview.name} onClose={() => setPreview(undefined)}>
      <div className="dialog-body stack"><p>{preview.description}</p>
        <p>{preview.graph.nodes?.map((item) => operations.find((operation) => operation.node_type === item.type)?.label ?? item.type).join(" → ")}</p>
        {error && <p className="notice" role="alert">{error}</p>}
        {canEdit && <button disabled={busy} onClick={() => void createDraft(preview.name, preview.graph)}>Use template</button>}
      </div>
    </Dialog>}
  </>;

  const visible = items.filter((item) => item.name.toLowerCase().includes(query.trim().toLowerCase()) &&
    (filter === "all" || item.archived === (filter === "archived"))).sort((a, b) =>
      sort === "name" ? a.name.localeCompare(b.name) : Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const currentPage = Math.min(page, Math.max(0, Math.ceil(visible.length / pageSize) - 1));
  return <>
    <header className="page-heading"><div><h1>Workflows</h1><p>Create, organize, and run your automations.</p></div>
      {canEdit && <button onClick={() => setCreateOpen(true)}><Icon name="plus" /> New workflow</button>}
    </header>
    {canEdit && <div className="workflow-start">
      <div className="workflow-start-title"><span className="feature-icon"><Icon name="spark" size={22} /></span>
        <div><h2>Start with an idea</h2><p>Describe a process and build a draft you can edit.</p></div></div>
      <button className="secondary" disabled={busy} onClick={() => void createDraft("Untitled workflow", undefined, true)}>
        Generate from a prompt
      </button>
    </div>}
    <section className="card data-card workflow-section">
      <div className="list-toolbar">
        <label className="search-field"><span className="sr-only">Search workflows</span><Icon name="search" />
          <input type="search" placeholder="Search workflows…" value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }} />
        </label>
        <label><span className="sr-only">Workflow status</span><select value={filter} onChange={(event) => { setFilter(event.target.value); setPage(0); }}>
          <option value="all">All statuses</option><option value="current">Current</option><option value="archived">Archived</option>
        </select></label>
        <label><span className="sr-only">Sort workflows</span><select value={sort} onChange={(event) => { setSort(event.target.value); setPage(0); }}>
          <option value="recent">Last updated</option><option value="name">Name A–Z</option>
        </select></label>
      </div>
    {error && <p className="notice" role="alert">{error}</p>}
      {busy && !items.length ? <p role="status" className="empty-state">Loading workflows…</p> : !visible.length ? <div className="empty-state">
        <span className="feature-icon"><Icon name="flow" size={24} /></span>
        <h2>{items.length ? "No matching workflows" : "No workflows yet"}</h2>
        <p>{items.length ? "Try another search or status." : "Create a workflow to start connecting steps."}</p>
      </div> : <div className="table-wrap"><table className="workflow-table">
        <thead><tr><th>Name</th><th>Status</th><th>Updated</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{visible.slice(currentPage * pageSize, (currentPage + 1) * pageSize).map((item) => <tr key={item.id}>
          <td><button className="text-button table-link" disabled={busy} onClick={() => void open(item.id)}>
            <span className="row-icon"><Icon name="flow" size={17} /></span>{item.name}
          </button></td>
          <td><span className={`status-pill ${item.archived ? "" : "status-draft"}`}>{item.archived ? "Archived" : `Draft revision ${item.revision}`}</span></td>
          <td><time dateTime={item.updated_at}>{new Date(item.updated_at).toLocaleDateString()}</time></td>
          <td><button className="icon-button text-button" aria-label={`Actions for ${item.name}`} title="Workflow actions"
            aria-expanded={rowMenu === item.id} onClick={() => setRowMenu(rowMenu === item.id ? "" : item.id)}><Icon name="dots" /></button>
            {rowMenu === item.id && <div className="row-menu">
              <button className="text-button" onClick={() => { setRowMenu(""); void open(item.id); }}>Open</button>
              {canEdit && <button className="text-button" onClick={() => { setRowMenu(""); setRename(item); }}>Rename</button>}
              {canEdit && <button className="text-button" onClick={() => void rowAction(async () =>
                saveItem(await api<Workflow>(base + "/" + encodeURIComponent(item.id) + "/duplicate", { method: "POST", csrf: session.csrf_token })))}>Duplicate</button>}
              <button className="text-button" onClick={() => void rowAction(async () => {
                const workflow = await api<Workflow>(base + "/" + encodeURIComponent(item.id));
                downloadWorkflow(workflow.name, workflow.graph);
              })}>Export JSON</button>
              {canEdit && <button className="text-button" onClick={() => {
                if (window.confirm(`${item.archived ? "Restore" : "Archive"} "${item.name}"?`)) void rowAction(async () =>
                  saveItem(await api<Workflow>(base + "/" + encodeURIComponent(item.id), { method: "PATCH", csrf: session.csrf_token,
                    body: { expected_revision: item.revision, archived: !item.archived } })));
              }}>{item.archived ? "Restore" : "Archive"}</button>}
            </div>}
          </td>
        </tr>)}</tbody></table></div>}
      <footer className="list-footer"><span>{visible.length} {visible.length === 1 ? "workflow" : "workflows"}</span>
        <label>Rows per page <select value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }}>
          <option>10</option><option>25</option><option>50</option>
        </select></label>
        <button className="secondary" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous</button>
        <button className="secondary" disabled={(currentPage + 1) * pageSize >= visible.length} onClick={() => setPage(currentPage + 1)}>Next</button>
      </footer>
    </section>
    {createOpen && <Dialog title="New workflow" onClose={() => setCreateOpen(false)}>
      <form className="dialog-body stack" onSubmit={create}>
        {error && <p className="notice" role="alert">{error}</p>}
        <label>Workflow name<input name="workflow_name" autoFocus required maxLength={120} placeholder="e.g. Daily sales report" /></label>
        <button disabled={busy || !operations.length}>Create workflow</button>
      </form>
    </Dialog>}
    {rename && <Dialog title="Rename workflow" onClose={() => setRename(undefined)}>
      <form className="dialog-body stack" onSubmit={(event) => {
        event.preventDefault();
        const name = String(new FormData(event.currentTarget).get("name")).trim();
        if (name) void rowAction(async () => {
          saveItem(await api<Workflow>(base + "/" + encodeURIComponent(rename.id), {
            method: "PATCH", csrf: session.csrf_token, body: { name, expected_revision: rename.revision },
          }));
          setRename(undefined);
        });
      }}>{error && <p className="notice" role="alert">{error}</p>}
        <label>Workflow name<input name="name" defaultValue={rename.name} autoFocus required maxLength={120} /></label>
        <button disabled={busy}>Rename workflow</button>
      </form>
    </Dialog>}
  </>;
}
