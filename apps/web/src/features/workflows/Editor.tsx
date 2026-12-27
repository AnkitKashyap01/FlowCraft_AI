import { useEffect, useState } from "react";
import type { Connection } from "@xyflow/react";
import { api } from "../../app/api";
import { RevisionPanel } from "../builder/RevisionPanel";
import { WebhookCredentialPicker } from "../connections/WebhookCredentialPicker";
import { RunInspector } from "../executions/RunInspector";
import type { Role, Session } from "../../app/api";
import { Canvas, edgeId } from "./Canvas";
import { NodeSettings } from "./NodeSettings";
import { Wiring } from "./Wiring";
import { errorMessage, fieldLabel, getOperation, portsFor } from "./types";
import type {
  Graph, GraphEdge, GraphNode, Operation, ValidationReport, Workflow, WorkflowVersion,
} from "./types";

const operationValue = (operation: Operation) => operation.node_type + ":" + (operation.operation ?? "");
const groups = ["trigger", "control", "programmable", "connector"] as const;
const groupNames = { trigger: "Triggers", control: "Control and data", programmable: "Programmable", connector: "Connectors" };

export function Editor({ workflow, base, session, role, operations, onClose, onUpdate, onDuplicate, clarification }: {
  workflow: Workflow;
  clarification?: string | null;
  base: string;
  session: Session;
  role: Role;
  operations: Operation[];
  onClose: () => void;
  onUpdate: (workflow: Workflow) => void;
  onDuplicate: (workflow: Workflow) => void;
}) {
  const [saved, setSaved] = useState(workflow);
  const [graph, setGraph] = useState(workflow.graph);
  const [name, setName] = useState(workflow.name);
  const [report, setReport] = useState(workflow.validation);
  const [versions, setVersions] = useState<WorkflowVersion[]>([]);
  const [picked, setPicked] = useState("");
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editorReset, setEditorReset] = useState(0);
  const path = base + "/" + encodeURIComponent(workflow.id);
  const workspacePath = base.replace(/\/workflows$/, "");
  const nodes = graph.nodes ?? [];
  const edges = graph.edges ?? [];
  const editable = role !== "viewer" && !saved.archived;
  const dirty = graph !== saved.graph || name !== saved.name;
  const selectedNode = nodes.find((node) => node.id === selected);

  useEffect(() => {
    let active = true;
    api<WorkflowVersion[]>(path + "/versions")
      .then((items) => { if (active) setVersions(items); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [path]);

  function loadDraft(updated: Workflow) {
    setSaved(updated);
    setGraph(updated.graph);
    setName(updated.name);
    setReport(updated.validation);
    setEditorReset((initial) => initial + 1);
    onUpdate(updated);
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  function save() {
    return perform(async () => {
      loadDraft(await api<Workflow>(path, {
        method: "PATCH", csrf: session.csrf_token,
        body: { expected_revision: saved.revision, name, graph },
      }));
      setNotice("Draft saved.");
    });
  }

  function publish() {
    return perform(async () => {
      const version = await api<WorkflowVersion>(path + "/publish", {
        method: "POST", csrf: session.csrf_token, body: { expected_revision: saved.revision },
      });
      setVersions((items) => [version, ...items.filter((item) => item.id !== version.id)]);
      setNotice(`Published revision ${version.revision}.`);
    });
  }

  function addNode() {
    const operation = operations.find((item) => operationValue(item) === picked);
    if (!operation || nodes.length >= 100) return;
    let ordinal = 1;
    while (nodes.some((node) => node.id === operation.node_type + "_" + ordinal)) ordinal += 1;
    const id = operation.node_type + "_" + ordinal;
    const node: GraphNode = {
      id, type: operation.node_type, version: operation.version, operation: operation.operation, config: {},
    };
    setGraph({
      ...graph,
      nodes: [...nodes, node],
      layout: { ...graph.layout, [id]: { x: 28 + (nodes.length % 3) * 230, y: 90 + Math.floor(nodes.length / 3) * 190 } },
    });
    setSelected(id);
  }

  function connect(connection: Connection) {
    const source = nodes.find((node) => node.id === connection.source);
    const target = nodes.find((node) => node.id === connection.target);
    if (!editable || !source || !target || source.id === target.id ||
      getOperation(operations, target)?.category === "trigger") return;
    const port = connection.sourceHandle ?? "main";
    if (!portsFor(getOperation(operations, source), source).includes(port)) return;
    const edge: GraphEdge = { from: source.id, to: target.id, port };
    if (!edges.some((existing) => edgeId(existing) === edgeId(edge))) {
      setGraph({ ...graph, edges: [...edges, edge] });
    }
  }

  function removeNode(id: string) {
    const { [id]: _position, ...layout } = graph.layout ?? {};
    setGraph({
      ...graph, layout,
      nodes: nodes.filter((node) => node.id !== id),
      edges: edges.filter((edge) => edge.from !== id && edge.to !== id),
    });
    setSelected("");
  }

  function changeNode(updated: GraphNode) {
    const ports = portsFor(getOperation(operations, updated), updated);
    setGraph({
      ...graph,
      nodes: nodes.map((node) => node.id === updated.id ? updated : node),
      edges: edges.filter((edge) => edge.from !== updated.id || ports.includes(edge.port)),
    });
  }

  return <section className="card workflow-editor">
    <button type="button" className="text-button back-button" disabled={dirty} onClick={onClose}>← Workflows</button>
    <div className="editor-header">
      <div><h2>{saved.name}</h2><p>Draft revision {saved.revision}{dirty ? " · Unsaved changes" : ""}</p></div>
      <div className="editor-actions">
        {editable && <button type="button" disabled={busy || !dirty || !name.trim()} onClick={save}>Save draft</button>}
        <button type="button" className="secondary" disabled={busy || dirty}
          onClick={() => perform(async () => {
            const next = await api<ValidationReport>(path + "/validate", {
              method: "POST", body: { expected_revision: saved.revision },
            });
            setReport(next);
            setNotice(next.ready ? "Workflow is ready to publish." : "Review the setup requirements.");
          })}>Validate draft</button>
        {role === "owner" && !saved.archived &&
          <button type="button" disabled={busy || dirty || !report.ready} onClick={publish}>Publish</button>}
      </div>
    </div>
    {error && <p className="notice" role="alert">{error}</p>}
    {notice && <p className="workflow-notice" role="status">{notice}</p>}
    {clarification && <p className="workflow-notice">{clarification}</p>}
    {editable && <RevisionPanel path={path} workflow={saved} session={session} dirty={dirty} onApplied={loadDraft} />}
    <div className="editor-grid">
      <div className="editor-main">
        {editable && <div className="node-toolbar">
          <label>Node type<select value={picked} onChange={(event) => setPicked(event.target.value)}>
            <option value="">Choose a node</option>
            {groups.map((group) => <optgroup key={group} label={groupNames[group]}>
              {operations.filter((operation) => operation.category === group).map((operation) =>
                <option key={operationValue(operation)} value={operationValue(operation)}>
                  {operation.label}{operation.operation ? " / " + fieldLabel(operation.operation) : ""}
                </option>)}
            </optgroup>)}
          </select></label>
          <button type="button" disabled={!picked || nodes.length >= 100 || busy} onClick={addNode}>Add node</button>
        </div>}
        <Canvas key={editorReset} graph={graph} operations={operations} selectedId={selected} onChange={setGraph}
          blockedIds={new Set(report.requirements.flatMap((item) => item.node_id ? [item.node_id] : []))}
          editable={editable && !busy} onSelect={setSelected} onConnect={connect} />
        <Wiring graph={graph} operations={operations} editable={editable && !busy} connect={connect}
          remove={(id) => setGraph({ ...graph, edges: edges.filter((edge) => edgeId(edge) !== id) })} />
      </div>
      <aside className="editor-settings">
        <label>Draft name<input value={name} maxLength={120} readOnly={!editable || busy}
          onChange={(event) => setName(event.target.value)} /></label>
        <label>Configure node<select value={selectedNode?.id ?? ""} onChange={(event) => setSelected(event.target.value)}>
          <option value="">Choose a node</option>
          {nodes.map((node) => <option key={node.id}>{node.id}</option>)}
        </select></label>
        {selectedNode && <NodeSettings key={selectedNode.id + ":" + editorReset} workspacePath={workspacePath}
          graph={graph} node={selectedNode} operation={getOperation(operations, selectedNode)}
          operations={operations} editable={editable && !busy} onChange={changeNode}
          signingField={selectedNode.type === "webhook_trigger" ? <WebhookCredentialPicker
            workspacePath={workspacePath} session={session} editable={editable && !busy} owner={role === "owner"}
            value={String(selectedNode.config.signing_connection_id ?? "")} onChange={(id) =>
              changeNode({ ...selectedNode, config: { ...selectedNode.config, signing_connection_id: id } })} /> : undefined}
          onRemove={() => removeNode(selectedNode.id)} />}
      </aside>
    </div>
    <section className="validation-results">
      <h3>Draft validation</h3>
      {dirty && <p>Save the draft to refresh validation.</p>}
      {!dirty && (report.ready ? <p>All graph checks passed.</p> : <ul>
        {report.requirements.map((item, index) => <li key={index}>
          {item.node_id && <button type="button" className="text-button" onClick={() => setSelected(item.node_id!)}>{item.node_id}</button>}
          {item.field && <strong>{fieldLabel(item.field)} </strong>}{item.message}
        </li>)}
      </ul>)}
    </section>
    <section className="version-history">
      <h3>Published versions</h3>
      {!versions.length ? <p>No published versions.</p> : <ul>{versions.map((version) => <li key={version.id}>
        <strong>Revision {version.revision}</strong> <span>{version.name}</span> <code>{version.id}</code>
      </li>)}</ul>}
    </section>
    <RunInspector workflow={saved} workspacePath={workspacePath} path={path} session={session}
      role={role} versions={versions} dirty={dirty} ready={report.ready} />
    <div className="editor-actions">
      <button type="button" className="secondary" disabled={busy} onClick={() => perform(async () => {
        loadDraft(await api<Workflow>(path));
        setVersions(await api<WorkflowVersion[]>(path + "/versions"));
      })}>Reload saved draft</button>
      {role !== "viewer" && <>
        <button type="button" className="secondary" disabled={busy || dirty}
          onClick={() => perform(async () => onDuplicate(await api<Workflow>(path + "/duplicate", {
            method: "POST", csrf: session.csrf_token,
          })))}>Duplicate workflow</button>
        <button type="button" className="secondary" disabled={busy || dirty}
          onClick={() => perform(async () => loadDraft(await api<Workflow>(path, {
            method: "PATCH", csrf: session.csrf_token,
            body: { expected_revision: saved.revision, archived: !saved.archived },
          })))}>{saved.archived ? "Restore workflow" : "Archive workflow"}</button>
      </>}
    </div>
  </section>;
}
