import { useEffect, useRef, useState } from "react";
import type { Connection, XYPosition } from "@xyflow/react";
import { api } from "../../app/api";
import { Dialog, Icon } from "../../app/ui";
import { RevisionPanel } from "../builder/RevisionPanel";
import type { Proposal } from "../builder/RevisionPanel";
import { WebhookCredentialPicker } from "../connections/WebhookCredentialPicker";
import { RunInspector } from "../executions/RunInspector";
import type { Role, Session } from "../../app/api";
import { Canvas, canvasNoteKey, edgeId } from "./Canvas";
import { CanvasNoteDialog } from "./CanvasNoteDialog";
import type { CanvasNote } from "./CanvasNoteDialog";
import { WorkflowSettingsPanel } from "./WorkflowSettingsPanel";
import { NodeSettings } from "./NodeSettings";
import { NodeData } from "./NodeData";
import type { components } from "../../generated/api";
import { NodePicker, rememberOperation } from "./NodePicker";
import { PinData } from "./PinData";
import { tidyLayout } from "./layout";
import { Wiring } from "./Wiring";
import { downloadWorkflow, readWorkflow } from "./workflow-file";
import { errorMessage, fieldLabel, getOperation, portsFor } from "./types";
import type {
  Graph, GraphEdge, GraphNode, Operation, ValidationReport, Workflow, WorkflowVersion,
} from "./types";

export function Editor({ workflow, base, session, role, operations, onClose, onUpdate, onDuplicate, startWithBuilder }: {
  workflow: Workflow;
  startWithBuilder?: boolean;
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
  const [selected, setSelected] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [picker, setPicker] = useState<{ connecting?: { id: string; port: string }; position?: XYPosition }>();
  const [context, setContext] = useState<{ left: number; top: number; position: XYPosition }>();
  const [tab, setTab] = useState<"editor" | "runs">("editor");
  const [runRequest, setRunRequest] = useState<{ target?: string }>();
  const [runDetail, setRunDetail] = useState<components["schemas"]["RunDetail"]>();
  const [runsOpen, setRunsOpen] = useState(false);
  const [builderOpen, setBuilderOpen] = useState(Boolean(startWithBuilder));
  const [proposal, setProposal] = useState<Proposal>();
  const [fitVersion, setFitVersion] = useState(0);
  const [detailNodeId, setDetailNodeId] = useState("");
  const [sourceNodeId, setSourceNodeId] = useState("");
  const [mappingPath, setMappingPath] = useState("");
  const [runStatus, setRunStatus] = useState("");
  const [help, setHelp] = useState(false);
  const [share, setShare] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [editingNote, setEditingNote] = useState<{ id?: string; note: CanvasNote }>();
  const [rename, setRename] = useState(false);
  const [past, setPast] = useState<Graph[]>([]);
  const [future, setFuture] = useState<Graph[]>([]);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [editorReset, setEditorReset] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const importFile = useRef<HTMLInputElement>(null);
  const historySection = useRef<HTMLElement>(null);
  const path = base + "/" + encodeURIComponent(workflow.id);
  const workspacePath = base.replace(/\/workflows$/, "");
  const nodes = graph.nodes ?? [];
  const edges = graph.edges ?? [];
  const editable = role !== "viewer" && !saved.archived;
  const dirty = graph !== saved.graph || name !== saved.name;
  const selectedNode = nodes.find((node) => node.id === selected);
  const detailNode = nodes.find((node) => node.id === detailNodeId);
  const sources = edges.filter((edge) => edge.to === detailNodeId);
  const source = sources.find((edge) => edge.from === sourceNodeId) ?? sources[0];
  const preview = builderOpen && !dirty && proposal?.expected_revision === saved.revision ? proposal : undefined;
  const nodeResults = !dirty && runDetail?.revision === saved.revision ? runDetail.nodes : [];
  const detailResult = nodeResults.find((result) => result.node_id === detailNodeId);
  const labelFor = (node: GraphNode) => node.display_name ?? getOperation(operations, node)?.label ?? fieldLabel(node.type);
  const nodeLabels = Object.fromEntries(nodes.map((node) => [node.id, labelFor(node)]));
  const running = runStatus === "running" || runStatus === "queued";

  useEffect(() => { heading.current?.focus({ preventScroll: true }); window.scrollTo(0, 0); }, []);
  useEffect(() => {
    if (!dirty) return;
    function beforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    function leaveEditor(event: Event) {
      if (!window.confirm("Discard unsaved changes to this workflow?")) event.preventDefault();
    }
    window.addEventListener("beforeunload", beforeUnload);
    window.addEventListener("flowcraft:leave-editor", leaveEditor);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      window.removeEventListener("flowcraft:leave-editor", leaveEditor);
    };
  }, [dirty]);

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
    setPast([]);
    setFuture([]);
    setSaveFailed(false);
    setSelectedIds((ids) => ids.filter((id) => updated.graph.nodes?.some((node) => node.id === id)));
    setSelected((id) => updated.graph.nodes?.some((node) => node.id === id) ? id : "");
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
      setSaveFailed(false);
      try {
        loadDraft(await api<Workflow>(path, {
          method: "PATCH", csrf: session.csrf_token,
          body: { expected_revision: saved.revision, name, graph },
        }));
      } catch (failure) {
        setSaveFailed(true);
        throw failure;
      }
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

  function editGraph(next: Graph, record = true) {
    if (record) {
      setPast((items) => [...items.slice(-49), graph]);
      setFuture([]);
    }
    setGraph(next);
  }

  function undo() {
    const previous = past.at(-1);
    if (!previous) return;
    setPast(past.slice(0, -1));
    setFuture([graph, ...future]);
    setGraph(previous);
  }

  function redo() {
    const next = future[0];
    if (!next) return;
    setPast([...past, graph]);
    setFuture(future.slice(1));
    setGraph(next);
  }

  function addNode(operation: Operation, position = picker?.position) {
    if (!editable || busy || nodes.length >= 100 || (picker?.connecting && operation.category === "trigger")) return;
    let ordinal = 1;
    while (nodes.some((node) => node.id === operation.node_type + "_" + ordinal)) ordinal += 1;
    const id = operation.node_type + "_" + ordinal;
    const node: GraphNode = {
      id, type: operation.node_type, version: operation.version, operation: operation.operation, config: {}, disabled: false,
    };
    const connection = picker?.connecting;
    const nextEdges = connection && nodes.some((item) => item.id === connection.id)
      ? [...edges, { from: connection.id, port: connection.port, to: id }] : edges;
    editGraph({
      ...graph,
      nodes: [...nodes, node],
      edges: nextEdges,
      layout: { ...graph.layout, [id]: position ?? { x: 28 + (nodes.length % 3) * 230, y: 90 + Math.floor(nodes.length / 3) * 150 } },
    });
    setSelected(id);
    setSelectedIds([id]);
    rememberOperation(operation);
    setPicker(undefined);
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
      editGraph({ ...graph, edges: [...edges, edge] });
    }
  }

  function removeNode(id: string) {
    const { [id]: _position, ...layout } = graph.layout ?? {};
    const { [id]: _pin, ...pinned_data } = graph.pinned_data ?? {};
    editGraph({
      ...graph, layout, pinned_data,
      nodes: nodes.filter((node) => node.id !== id),
      edges: edges.filter((edge) => edge.from !== id && edge.to !== id),
    });
    setSelected("");
    setSelectedIds((ids) => ids.filter((item) => item !== id));
  }

  function changeNode(updated: GraphNode) {
    const ports = portsFor(getOperation(operations, updated), updated);
    editGraph({
      ...graph,
      nodes: nodes.map((node) => node.id === updated.id ? updated : node),
      edges: edges.filter((edge) => edge.from !== updated.id || ports.includes(edge.port)),
    });
  }

  function tidy() {
    editGraph({ ...graph, layout: tidyLayout(graph) });
    setFitVersion((value) => value + 1);
  }

  function execute(target?: string) {
    if (editable && !dirty && (report.ready || target) && !running && !preview) {
      setTab("editor");
      setRunsOpen(true);
      setDetailNodeId("");
      setRunRequest({ target });
    }
  }

  function focusStep(id: string, revision = saved.revision) {
    if (revision !== saved.revision || !nodes.some((node) => node.id === id) || preview) return false;
    setTab("editor");
    setPicker(undefined);
    setBuilderOpen(false);
    setSelected(id);
    setSelectedIds([id]);
    window.requestAnimationFrame(() => document.querySelector(".editor-grid")?.scrollIntoView({ block: "nearest" }));
    return true;
  }

  function openDetails(id: string) {
    if (preview) return;
    setSourceNodeId("");
    setMappingPath("");
    setDetailNodeId(id);
  }

  function addNote(position?: XYPosition) {
    const count = Object.keys(graph.notes ?? {}).length;
    if (!editable || preview || count >= 100) return;
    setEditingNote({ note: { ...(position ?? { x: 48 + count * 24, y: 28 + count * 24 }), text: "", color: "amber" } });
    setContext(undefined);
  }

  function editNote(id: string) {
    const note = (preview?.graph ?? graph).notes?.[id];
    if (note) setEditingNote({ id, note });
  }

  function toggleStep(node: GraphNode) {
    changeNode({ ...node, disabled: !node.disabled });
  }

  function canDisable(node: GraphNode) {
    return getOperation(operations, node)?.category === "connector" || node.type === "code" || node.type === "set_fields";
  }

  function leave() {
    if (!dirty || window.confirm("Discard unsaved changes to this workflow?")) onClose();
  }

  function reload() {
    if (dirty && !window.confirm("Reload the saved version and discard your unsaved changes?")) return;
    void perform(async () => {
      loadDraft(await api<Workflow>(path));
      setVersions(await api<WorkflowVersion[]>(path + "/versions"));
    });
  }

  function nodeSettings(node: GraphNode, useMapping = false) {
    return <NodeSettings key={node.id + ":" + editorReset} workspacePath={workspacePath}
      graph={graph} node={node} operation={getOperation(operations, node)} operations={operations}
      editable={editable && !busy} onChange={changeNode}
      mappingPath={useMapping ? mappingPath : undefined}
      requirements={report.requirements.filter((issue) => issue.node_id === node.id)}
      signingField={node.type === "webhook_trigger" ? <WebhookCredentialPicker
        workspacePath={workspacePath} session={session} editable={editable && !busy} owner={role === "owner"}
        value={String(node.config.signing_connection_id ?? "")} onChange={(id) =>
          changeNode({ ...node, config: { ...node.config, signing_connection_id: id } })} /> : undefined}
      onRemove={() => { setDetailNodeId(""); removeNode(node.id); }} />;
  }

  const clipboard = useRef<{ nodes: GraphNode[]; edges: GraphEdge[]; layout: Graph["layout"] }>(null);
  function copy() {
    const ids = new Set(selectedIds);
    const copied = nodes.filter((node) => ids.has(node.id));
    if (!copied.length) return false;
    clipboard.current = { nodes: copied, edges: edges.filter((edge) => ids.has(edge.from) && ids.has(edge.to)), layout: graph.layout };
    return true;
  }
  function paste() {
    const value = clipboard.current;
    if (!value || nodes.length + value.nodes.length > 100) return;
    const used = new Set(nodes.map((node) => node.id));
    const ids = new Map(value.nodes.map((node) => {
      let index = 1;
      while (used.has(`${node.type}_${index}`)) index += 1;
      const id = `${node.type}_${index}`;
      used.add(id);
      return [node.id, id] as const;
    }));
    const remap = (input: unknown): unknown => {
      if (Array.isArray(input)) return input.map(remap);
      if (!input || typeof input !== "object") return input;
      return Object.fromEntries(Object.entries(input).map(([key, child]) => {
        if (key === "$ref" && typeof child === "string") {
          const dot = child.indexOf(".");
          const id = dot > 0 && ids.get(child.slice(0, dot));
          if (id) return [key, id + child.slice(dot)];
        }
        return [key, remap(child)];
      }));
    };
    const next = value.nodes.map((node) => ({ ...node, id: ids.get(node.id)!, config: remap(node.config) as GraphNode["config"] }));
    const layout = { ...graph.layout };
    value.nodes.forEach((node, index) => {
      const previous = value.layout?.[node.id] ?? { x: 28 + index * 230, y: 90 };
      layout[ids.get(node.id)!] = { x: previous.x + 36, y: previous.y + 36 };
    });
    editGraph({ ...graph, layout, nodes: [...nodes, ...next], edges: [...edges,
      ...value.edges.map((edge) => ({ ...edge, from: ids.get(edge.from)!, to: ids.get(edge.to)! }))] });
    setSelectedIds(next.map((node) => node.id));
    setSelected(next.at(-1)!.id);
  }

  return <section className="workflow-editor" onKeyDown={(event) => {
    if (event.defaultPrevented) return;
    const modifier = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (modifier && key === "s") {
      event.preventDefault();
      if (editable && dirty && !busy && name.trim()) void save();
      return;
    }
    if (modifier && event.key === "Enter") { event.preventDefault(); execute(); return; }
    const typing = event.target instanceof Element && Boolean(event.target.closest("input, textarea, select, [contenteditable]"));
    if (typing || !editable || busy || tab !== "editor" || preview) return;
    if (modifier && ["z", "c", "v", "d", "a"].includes(key)) {
      if (key === "c" && !copy()) return;
      event.preventDefault();
      if (key === "z") event.shiftKey ? redo() : undo();
      if (key === "v") paste();
      if (key === "d" && copy()) paste();
      if (key === "a") setSelectedIds(nodes.map((node) => node.id));
    }
    if (!modifier && key === "n" && nodes.length < 100) { event.preventDefault(); setBuilderOpen(false); setPicker({}); }
    if (key === "?") setHelp(true);
    if (key === "escape") { setContext(undefined); setMenuOpen(false); }
  }}>
    <div className="editor-crumb"><button type="button" className="text-button back-button" onClick={leave}>
      <Icon name="arrow" size={15} /> Workflows</button><Icon name="chevron" size={13} /><span>Workflow editor</span></div>
    <header className="editor-header">
      <div className="editor-title">
        {rename ? <form onSubmit={(event) => { event.preventDefault(); setRename(false); }}>
          <input aria-label="Draft name" autoFocus value={name} maxLength={120} onChange={(event) => setName(event.target.value)}
            onBlur={() => setRename(false)} onKeyDown={(event) => { if (event.key === "Escape") setRename(false); }} />
        </form> : <div className="editor-name"><h1 ref={heading} tabIndex={-1}>{name || saved.name}</h1>
          {editable && <button className="icon-button text-button" title="Rename workflow" aria-label="Rename workflow"
            onClick={() => setRename(true)}><Icon name="settings" size={16} /></button>}</div>}
        <p><span>Draft revision {saved.revision}</span> <span className={"save-label" + (dirty ? " is-dirty" : "")} role="status">
          <i />{saveFailed ? "Save failed" : busy ? "Working…" : dirty ? "Unsaved changes" : "Saved"}</span></p>
      </div>
      <div className="editor-actions">
        {editable && <button className="secondary" type="button" disabled={busy || !dirty || !name.trim()} onClick={save}>Save draft</button>}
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
        <div className="editor-menu">
          <button type="button" className="secondary icon-button" aria-label="Workflow options" aria-expanded={menuOpen}
            onClick={() => setMenuOpen(!menuOpen)}><Icon name="dots" /></button>
          {menuOpen && <div className="row-menu">
            <button type="button" className="text-button" onClick={() => { setSettingsOpen(true); setMenuOpen(false); }}>Workflow settings</button>
            <button type="button" className="text-button" onClick={() => { setShare(true); setMenuOpen(false); }}>Share workflow link</button>
            <button type="button" className="text-button" onClick={() => { downloadWorkflow(name, graph); setMenuOpen(false); }}>Export JSON</button>
            {editable && <button type="button" className="text-button" disabled={busy} onClick={() => {
              setMenuOpen(false);
              importFile.current?.click();
            }}>Import JSON</button>}
            <button type="button" className="text-button" onClick={() => {
              setTab("editor");
              setMenuOpen(false);
              window.requestAnimationFrame(() => historySection.current?.scrollIntoView({ block: "start" }));
            }}>Published versions</button>
            <button type="button" className="text-button" onClick={() => { setHelp(true); setMenuOpen(false); }}>Keyboard shortcuts</button>
          </div>}
        </div>
      </div>
    </header>
    <input type="file" ref={importFile} accept=".json,application/json" hidden onChange={async (event) => {
      const input = event.currentTarget;
      const file = input.files?.[0];
      input.value = "";
      if (!file || !editable || busy) return;
      setError("");
      try {
        const imported = readWorkflow(await file.text());
        if (nodes.length && !window.confirm("Replace this draft with the imported graph? You can undo this change before saving.")) return;
        editGraph(imported);
        setSelected("");
        setSelectedIds([]);
        setTab("editor");
        setNotice("Graph imported. Save the draft to validate it.");
      } catch (failure) { setError(errorMessage(failure)); }
    }} />
    <nav className="editor-tabs" aria-label="Workflow views">
      <button className="text-button" aria-current={tab === "editor" ? "page" : undefined} onClick={() => setTab("editor")}><Icon name="flow" /> Editor</button>
      <button className="text-button" aria-current={tab === "runs" ? "page" : undefined} onClick={() => { setPicker(undefined); setTab("runs"); }}><Icon name="clock" /> Executions</button>
    </nav>
    {error && <p className="notice" role="alert">{error}</p>}
    {notice && <p className="workflow-notice" role="status">{notice}</p>}
    <div className={"editor-grid" + (picker || builderOpen || selectedNode ? " has-editor-panel" : "") +
      (runsOpen ? " has-run-activity" : "")} hidden={tab !== "editor"}>
      <div className="editor-main">
        <div className="canvas-toolbar">
          <div className="canvas-info"><span>{preview ? "Proposal preview" : `${nodes.length} ${nodes.length === 1 ? "step" : "steps"}`}</span>
            {selectedIds.length > 1 && <span>{selectedIds.length} selected</span>}</div>
          {editable && <div className="canvas-tools">
            <button className="secondary icon-button" title="Undo" aria-label="Undo" disabled={busy || !past.length || Boolean(preview)} onClick={undo}>↶</button>
            <button className="secondary icon-button" title="Redo" aria-label="Redo" disabled={busy || !future.length || Boolean(preview)} onClick={redo}>↷</button>
            <button className="secondary icon-button" title="Tidy canvas" aria-label="Tidy canvas" disabled={busy || nodes.length < 2 || Boolean(preview)} onClick={tidy}><Icon name="grid" size={16} /></button>
            <button type="button" className="secondary" disabled={busy || Boolean(preview) || Object.keys(graph.notes ?? {}).length >= 100}
              onClick={() => addNote()}>Add sticky note</button>
            <button type="button" className="secondary" aria-pressed={builderOpen}
              onClick={() => { setPicker(undefined); setBuilderOpen(!builderOpen); }}><Icon name="spark" /> AI builder</button>
            <button type="button" disabled={busy || nodes.length >= 100 || Boolean(preview)}
              onClick={() => { setBuilderOpen(false); setPicker({}); }}><Icon name="plus" /> Add node</button>
          </div>}
        </div>
        <Canvas key={`${editorReset}:${fitVersion}:${preview ? "preview" : "draft"}`}
          graph={preview?.graph ?? graph} operations={operations} selectedIds={preview ? [] : selectedIds} onChange={editGraph}
          blockedIds={new Set((preview?.validation ?? report).requirements.flatMap((item) => item.node_id ? [item.node_id] : []))}
          editable={editable && !busy && !preview} results={preview ? [] : nodeResults}
          proposedIds={preview?.changed_node_ids ?? []} onFocusNode={(id) => { if (!preview) setSelected(id); }}
          onOpenNode={openDetails} onOpenNote={editNote} onConnect={connect}
          onSelection={(ids) => { if (!preview) { setSelectedIds(ids); if (ids.length) setSelected(ids.at(-1)!); } }}
          onConnectEmpty={({ id, port, position }) => { setBuilderOpen(false); setPicker({ connecting: { id, port }, position }); }}
          onDropOperation={addNode} onContext={setContext} />
        {!nodes.length && !picker && !preview && <div className="canvas-empty">
          <span className="feature-icon"><Icon name="bolt" size={24} /></span>
          <h2>{editable ? "Add your first step" : "This workflow has no steps"}</h2>
          {editable && <><p>Choose what starts this workflow.</p>
            <button className="secondary" onClick={() => { setBuilderOpen(false); setPicker({}); }}><Icon name="plus" /> Choose a trigger</button></>}
        </div>}
        {editable && nodes.length > 0 && <div className="canvas-run">
          <button title={dirty ? "Save the draft before running" : !report.ready ? "Resolve setup requirements before running" : undefined}
            disabled={busy || dirty || !report.ready || running || Boolean(preview)} onClick={() => execute()}>
            <Icon name="play" size={17} />{running ? "Running…" : "Execute workflow"}
          </button>
        </div>}
        {context && <div className="canvas-context row-menu" style={{ left: "min(" + context.left + "px, calc(100% - 180px))",
          top: "min(" + context.top + "px, calc(100% - 160px))" }}>
          <button className="text-button" onClick={() => { setPicker({ position: context.position }); setContext(undefined); }}>Add node here</button>
          <button className="text-button" onClick={() => addNote(context.position)}>Add sticky note here</button>
          <button className="text-button" disabled={!clipboard.current} onClick={() => { paste(); setContext(undefined); }}>Paste</button>
          <button className="text-button" onClick={() => { setSelectedIds(nodes.map((node) => node.id)); setContext(undefined); }}>Select all</button>
          <button className="text-button" disabled={nodes.length < 2} onClick={() => { tidy(); setContext(undefined); }}>Tidy canvas</button>
        </div>}
      </div>
      {picker && <NodePicker operations={operations} first={!nodes.length} connecting={Boolean(picker.connecting)}
        onChoose={addNode} onClose={() => setPicker(undefined)} />}
      {editable && <RevisionPanel path={path} workflow={saved} session={session} dirty={dirty}
        open={builderOpen && !picker} proposal={proposal} onProposal={setProposal} onClose={() => setBuilderOpen(false)}
        onApplied={(updated, nodeId) => {
          loadDraft(updated);
          if (nodeId) {
            setBuilderOpen(false);
            setSelected(nodeId);
            setSelectedIds([nodeId]);
            setSourceNodeId("");
            setMappingPath("");
            setDetailNodeId(nodeId);
          }
        }} />}
      {!picker && !builderOpen && selectedNode && <aside className="editor-settings">
        <div className="inspector-heading"><h2>{labelFor(selectedNode)}</h2>
          <button className="icon-button text-button" aria-label="Close step inspector" onClick={() => setSelected("")}><Icon name="close" /></button>
        </div>
        <label>Configure node<select value={selectedNode?.id ?? ""} onChange={(event) => {
          setSelected(event.target.value);
          setSelectedIds(event.target.value ? [event.target.value] : []);
        }}>
          <option value="">Choose a node</option>
          {nodes.map((node) => <option key={node.id} value={node.id}>{labelFor(node)}</option>)}
        </select></label>
        <button className="secondary" onClick={() => openDetails(selectedNode.id)}>Open step details</button>
        {editable && !busy && canDisable(selectedNode) && <button type="button" className="secondary"
          onClick={() => toggleStep(selectedNode)}>{selectedNode.disabled ? "Enable step" : "Disable step"}</button>}
        {nodeResults.some((node) => node.node_id === selectedNode.id) &&
          <NodeData title="Run output" result={nodeResults.find((node) => node.node_id === selectedNode.id)} />}
        {!detailNode && nodeSettings(selectedNode)}
      </aside>}
    </div>
    <RunInspector workflow={saved} workspacePath={workspacePath} path={path} session={session}
      role={role} versions={versions} dirty={dirty} ready={report.ready} request={runRequest}
      onRunStatus={setRunStatus} onRunDetail={setRunDetail} onFocusNode={focusStep} nodeLabels={nodeLabels}
      history={tab === "runs"} expanded={runsOpen} onToggle={() => setRunsOpen(!runsOpen)}
      onPrepareReplay={() => {
        setTab("editor");
        setRunsOpen(true);
        window.requestAnimationFrame(() => document.querySelector(".run-controls textarea")?.scrollIntoView({ block: "nearest" }));
      }} />
    <div className="editor-support" hidden={tab !== "editor"}>
      <div>
        <Wiring graph={graph} operations={operations} editable={editable && !busy} connect={connect}
          remove={(id) => editGraph({ ...graph, edges: edges.filter((edge) => edgeId(edge) !== id) })} />
      </div>
      <section className="validation-results">
        <h3>Draft validation</h3>
        {dirty && <p>Save the draft to refresh validation.</p>}
        {!dirty && (report.ready ? <p>All graph checks passed.</p> : <ul>
          {report.requirements.map((item, index) => <li key={index}>
            {item.node_id && <button type="button" className="text-button" onClick={() => {
              focusStep(item.node_id!); openDetails(item.node_id!);
            }}>{nodeLabels[item.node_id] ?? item.node_id}</button>}
            {item.field && <strong>{fieldLabel(item.field)} </strong>}{item.message}
          </li>)}
        </ul>)}
      </section>
    </div>
    <section className="version-history" ref={historySection} hidden={tab !== "editor"}>
      <h3>Published versions</h3>
      {!versions.length ? <p>No published versions.</p> : <ul>{versions.map((version) => <li key={version.id}>
        <strong>Revision {version.revision}</strong> <span>{version.name}</span> <code>{version.id}</code>
      </li>)}</ul>}
    </section>
    <div className="editor-actions editor-footer" hidden={tab !== "editor"}>
      <button type="button" className="secondary" disabled={busy} onClick={reload}>Reload saved draft</button>
      {role !== "viewer" && <>
        <button type="button" className="secondary" disabled={busy || dirty}
          onClick={() => perform(async () => onDuplicate(await api<Workflow>(path + "/duplicate", {
            method: "POST", csrf: session.csrf_token,
          })))}>Duplicate workflow</button>
        <button type="button" className="secondary" disabled={busy || dirty}
          onClick={() => {
            if (saved.archived || window.confirm("Archive this workflow?")) void perform(async () => loadDraft(await api<Workflow>(path, {
              method: "PATCH", csrf: session.csrf_token,
              body: { expected_revision: saved.revision, archived: !saved.archived },
            })));
          }}>{saved.archived ? "Restore workflow" : "Archive workflow"}</button>
      </>}
    </div>
    {settingsOpen && <WorkflowSettingsPanel settings={graph.settings ?? { execution_data: "all" }} base={base} workflowId={saved.id}
      editable={editable && !busy && !preview} onClose={() => setSettingsOpen(false)}
      onApply={(settings) => { editGraph({ ...graph, settings }); setSettingsOpen(false); }} />}
    {editingNote && <CanvasNoteDialog note={editingNote.note} editable={editable && !busy && !preview}
      onClose={() => setEditingNote(undefined)}
      onApply={(note) => {
        const id = editingNote.id ?? crypto.randomUUID();
        editGraph({ ...graph, notes: { ...graph.notes, [id]: note } });
        setSelectedIds([canvasNoteKey(id)]);
        setEditingNote(undefined);
      }}
      onRemove={editingNote.id ? () => {
        const { [editingNote.id!]: _, ...notes } = graph.notes ?? {};
        editGraph({ ...graph, notes }); setEditingNote(undefined);
      } : undefined} />}
    {help && <Dialog title="Keyboard shortcuts" onClose={() => setHelp(false)}>
      <dl className="dialog-body shortcut-list">
        {[["Add a step", "N"], ["Save draft", "Ctrl / ⌘ + S"], ["Execute saved draft", "Ctrl / ⌘ + Enter"],
          ["Undo", "Ctrl / ⌘ + Z"], ["Redo", "Ctrl / ⌘ + Shift + Z"], ["Select all", "Ctrl / ⌘ + A"],
          ["Copy / paste / duplicate", "Ctrl / ⌘ + C / V / D"], ["Remove selection", "Delete"]].map(([label, key]) =>
          <div key={label}><dt>{label}</dt><dd><kbd>{key}</kbd></dd></div>)}
      </dl>
    </Dialog>}
    {share && <Dialog title="Share workflow link" onClose={() => setShare(false)}>
      <div className="dialog-body stack">
        <p>Anyone who already has access to this workspace can open the link.</p>
        <label>Workflow link<input readOnly value={window.location.href} onFocus={(event) => event.currentTarget.select()} /></label>
        <button onClick={async () => {
          try {
            await navigator.clipboard.writeText(window.location.href);
            setShare(false);
            setNotice("Workflow link copied.");
          } catch {
            setError("Copy the link from the field if your browser blocks clipboard access.");
          }
        }}>Copy link</button>
        {error && <p className="notice" role="alert">{error}</p>}
      </div>
    </Dialog>}
    {detailNode && <Dialog className="step-dialog" title={labelFor(detailNode)}
      onClose={() => setDetailNodeId("")}>
      <div className="step-detail-grid">
        <div>
          {sources.length > 1 && <label>Source step<select value={source?.from ?? ""} onChange={(event) => {
            setSourceNodeId(event.target.value); setMappingPath("");
          }}>
            {[...new Set(sources.map((edge) => edge.from))].map((id) => <option key={id} value={id}>{nodeLabels[id] ?? id}</option>)}
          </select></label>}
          {source && <NodeData title="Upstream output" result={nodeResults.find((result) => result.node_id === source.from)}
            selectedPath={mappingPath.startsWith(source.from + ".") ? mappingPath.slice(source.from.length + 1) : undefined}
            onMap={editable ? (path) => setMappingPath(source.from + "." + path) : undefined} />}
          {mappingPath && <p>Selected field <code>{mappingPath}</code></p>}
          <NodeData title="Captured input" result={detailResult} recordedInput />
        </div>
        <section><div className="step-test-actions"><h3>Parameters</h3>
          {editable && <button type="button" disabled={dirty || busy || running}
            onClick={() => execute(detailNode.id)}>Execute step</button>}
          {editable && !busy && canDisable(detailNode) && <button type="button" className="secondary"
            onClick={() => toggleStep(detailNode)}>{detailNode.disabled ? "Enable step" : "Disable step"}</button>}
          {editable && dirty && <button type="button" className="secondary" disabled={busy || !name.trim()} onClick={save}>Save step changes</button>}
        </div>{nodeSettings(detailNode, true)}</section>
        <div>
          <NodeData title="Output" result={detailResult} />
          {editable && !detailNode.disabled && portsFor(getOperation(operations, detailNode), detailNode).includes("main") &&
            <PinData key={detailNode.id} pinned={graph.pinned_data?.[detailNode.id]} sample={detailResult?.port === "main" ? detailResult.data : undefined}
              hasPin={Object.hasOwn(graph.pinned_data ?? {}, detailNode.id)}
              onPin={(value) => editGraph({ ...graph, pinned_data: { ...graph.pinned_data, [detailNode.id]: value } })}
              onRemove={() => {
                const { [detailNode.id]: _, ...pinned_data } = graph.pinned_data ?? {};
                editGraph({ ...graph, pinned_data });
              }} />}
        </div>
      </div>
    </Dialog>}
  </section>;
}
