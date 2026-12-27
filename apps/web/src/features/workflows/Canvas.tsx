import { useRef } from "react";
import { Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, SelectionMode } from "@xyflow/react";
import type {
  Connection, EdgeChange, Node as CanvasNode, NodeChange, NodeProps, NodeTypes, ReactFlowInstance, XYPosition,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Icon } from "../../app/ui";
import { nodeCategory, nodeIcons, operationKey } from "./NodePicker";
import { fieldLabel, getOperation, portsFor } from "./types";
import type { Graph, GraphEdge, Operation } from "./types";
import type { NodeResult } from "./NodeData";
import type { CanvasNote } from "./CanvasNoteDialog";

type NoteNode = CanvasNode<CanvasNote, "note">;
export const canvasNoteKey = (id: string) => "note:" + id;
const noteId = (key: string) => key.startsWith("note:") ? key.slice(5) : undefined;

type FlowNode = CanvasNode<{
  label: string;
  action?: string | null;
  ports: string[];
  trigger: boolean;
  blocked: boolean;
  category: ReturnType<typeof nodeCategory>;
  status?: string;
  proposed: boolean;
  disabled: boolean;
  pinned: boolean;
  toolNames?: string[];
  addStep?: (port: string) => void;
}, "flowcraft">;

const nodeWidth = 182;
const headerHeight = 64;
const portHeight = 20;
const handleSize = 12;
const portCenter = (index: number) => headerHeight + index * portHeight + portHeight / 2;

function CardNode({ data, selected }: NodeProps<FlowNode>) {
  return <div className={`flow-node node-color-${data.category}${selected ? " selected" : ""}${data.trigger ? " trigger" : ""}${data.proposed ? " node-proposed" : ""}${data.disabled ? " node-disabled" : ""}`}>
    {!data.trigger && <Handle type="target" position={Position.Left} aria-label={`${data.label} input`} />}
    <div className="node-heading">
      <span className="canvas-node-icon"><Icon name={nodeIcons[data.category]} size={21} /></span>
      <div><strong title={data.label}>{data.label}</strong>
        {data.action && <span title={fieldLabel(data.action)}>{fieldLabel(data.action)}</span>}
        {data.toolNames && <span title={data.toolNames.join(", ")}>
          {data.toolNames.length ? data.toolNames.join(", ") : "No tools granted"}
        </span>}
        {data.pinned && <span>Test data pinned</span>}
        {data.disabled && !data.status && <small>Disabled</small>}
        {data.status ? <small className={`node-status status-${data.status}`}>{fieldLabel(data.status)}</small>
          : data.blocked && <small>Needs setup</small>}
      </div>
    </div>
    <div className="node-ports">
      {data.ports.map((port, index) => <div key={port} className="node-port">
        <span>{port}</span>
        <Handle id={port} type="source" position={Position.Right} aria-label={`${data.label} ${port} output`}
          style={{ top: portCenter(index) }} />
        {data.addStep && <button type="button" className="node-port-add nodrag nopan secondary"
          style={{ top: portCenter(index) - 9 }}
          aria-label={`Add step after ${data.label}, ${port} output`}
          title={`Add step to ${port}`} onClick={(event) => { event.stopPropagation(); data.addStep?.(port); }}>+</button>}
      </div>)}
    </div>
  </div>;
}

function StickyNote({ data, selected }: NodeProps<NoteNode>) {
  return <div className={`canvas-note canvas-note-${data.color ?? "amber"}${selected ? " selected" : ""}`}>
    <span>{data.text}</span>
  </div>;
}

type WorkflowCanvasNode = FlowNode | NoteNode;
const nodeTypes = { flowcraft: CardNode, note: StickyNote } satisfies NodeTypes;
export const edgeId = (edge: GraphEdge) => `${edge.from}/${edge.port}/${edge.to}`;

type Props = {
  graph: Graph;
  operations: Operation[];
  selectedIds: string[];
  blockedIds: Set<string>;
  editable: boolean;
  onChange: (graph: Graph, record?: boolean) => void;
  onSelection: (ids: string[]) => void;
  onFocusNode: (id: string) => void;
  onOpenNode: (id: string) => void;
  onOpenNote: (id: string) => void;
  onConnect: (connection: Connection) => void;
  onConnectEmpty: (source: { id: string; port: string; position: XYPosition }) => void;
  onDropOperation: (operation: Operation, position: XYPosition) => void;
  onContext: (point: { left: number; top: number; position: XYPosition }) => void;
  results: NodeResult[];
  proposedIds: string[];
};

export function Canvas({
  graph, operations, selectedIds, blockedIds, editable, onChange, onSelection, onFocusNode, onOpenNode, onOpenNote, onConnect,
  onConnectEmpty, onDropOperation, onContext, results, proposedIds,
}: Props) {
  const instance = useRef<ReactFlowInstance<WorkflowCanvasNode>>(null);
  const surface = useRef<HTMLDivElement>(null);
  const movement = useRef(false);
  const graphNodes = graph.nodes ?? [];
  const graphEdges = graph.edges ?? [];
  const runNodes = new Map(results.map((result) => [result.node_id, result]));
  const nodes: FlowNode[] = graphNodes.map((node, index) => {
    const operation = getOperation(operations, node);
    const ports = portsFor(operation, node);
    const trigger = operation?.category === "trigger";
    const tools = node.config.tools;
    const height = headerHeight + ports.length * portHeight + 8;
    const handles: NonNullable<FlowNode["handles"]> = ports.map((port, index) => ({
      id: port, type: "source", position: Position.Right,
      x: nodeWidth - handleSize / 2, y: portCenter(index) - handleSize / 2,
      width: handleSize, height: handleSize,
    }));
    if (!trigger) handles.push({
      id: null, type: "target", position: Position.Left,
      x: -handleSize / 2, y: (height - handleSize) / 2, width: handleSize, height: handleSize,
    });
    return {
      id: node.id,
      type: "flowcraft",
      width: nodeWidth, height, handles,
      measured: { width: nodeWidth, height },
      position: graph.layout?.[node.id] ?? { x: 32 + index * 220, y: 80 },
      draggable: editable,
      ariaLabel: node.display_name ?? operation?.label ?? fieldLabel(node.type),
      selected: selectedIds.includes(node.id),
      data: {
        label: node.display_name ?? operation?.label ?? fieldLabel(node.type),
        action: node.operation,
        ports,
        trigger,
        blocked: blockedIds.has(node.id),
        category: nodeCategory(operation),
        status: runNodes.get(node.id)?.status,
        proposed: proposedIds.includes(node.id),
        disabled: Boolean(node.disabled),
        pinned: !node.disabled && Object.hasOwn(graph.pinned_data ?? {}, node.id),
        toolNames: node.type === "ai_agent" ? (Array.isArray(tools) ? tools : []).flatMap((tool) => {
          if (!tool || typeof tool.operation !== "string") return [];
          const connector = operations.find((item) =>
            item.node_type === tool.node_type && item.operation === tool.operation);
          return [connector ? `${connector.label} · ${fieldLabel(tool.operation)}` : fieldLabel(tool.operation)];
        }) : undefined,
        addStep: editable && graphNodes.length < 100 ? (port) => {
          const origin = graph.layout?.[node.id] ?? { x: 32 + index * 220, y: 80 };
          const occupied = new Set(Object.values(graph.layout ?? {}).map(({ x, y }) => `${x}:${y}`));
          const position = { x: origin.x + 264, y: origin.y + ports.indexOf(port) * 156 };
          while (occupied.has(`${position.x}:${position.y}`)) position.y += 156;
          onConnectEmpty({ id: node.id, port, position });
        } : undefined,
      },
    };
  });
  const notes: NoteNode[] = Object.entries(graph.notes ?? {}).map(([id, note]) => ({
    id: canvasNoteKey(id), type: "note", data: note, position: { x: note.x, y: note.y },
    draggable: editable, connectable: false, deletable: editable, width: 220, zIndex: 0,
    selected: selectedIds.includes(canvasNoteKey(id)), ariaLabel: "Sticky note " + (note.text ?? "").slice(0, 80),
  }));

  function updateNodes(changes: NodeChange<WorkflowCanvasNode>[]) {
    let chosen = selectedIds;
    for (const change of changes) {
      if (change.type === "select") chosen = change.selected
        ? [...chosen.filter((id) => id !== change.id), change.id] : chosen.filter((id) => id !== change.id);
      if (change.type === "remove") chosen = chosen.filter((id) => id !== change.id);
    }
    if (chosen !== selectedIds) onSelection(chosen);
    if (!editable) return;
    let layout = { ...graph.layout };
    const writtenNotes = { ...graph.notes };
    const removed = new Set<string>();
    let changed = false;
    for (const change of changes) {
      if (change.type === "remove") {
        const id = noteId(change.id);
        if (id) delete writtenNotes[id];
        else {
          removed.add(change.id);
          const { [change.id]: _position, ...rest } = layout;
          layout = rest;
        }
        changed = true;
      }
      if (change.type === "position" && change.position) {
        const id = noteId(change.id);
        if (id) {
          if (writtenNotes[id]) writtenNotes[id] = { ...writtenNotes[id], ...change.position };
        } else layout[change.id] = change.position;
        changed = true;
      }
    }
    if (changed) {
      const dragging = changes.some((change) => change.type === "position" && change.dragging);
      const record = !movement.current || changes.some((change) => change.type === "remove");
      movement.current = dragging;
      onChange({
        ...graph, layout, notes: writtenNotes,
        pinned_data: removed.size
          ? Object.fromEntries(Object.entries(graph.pinned_data ?? {}).filter(([id]) => !removed.has(id)))
          : graph.pinned_data,
        nodes: graphNodes.filter((node) => !removed.has(node.id)),
        edges: graphEdges.filter((edge) => !removed.has(edge.from) && !removed.has(edge.to)),
      }, record);
    }
  }

  function updateEdges(changes: EdgeChange[]) {
    if (!editable) return;
    const removed = new Set(changes.filter((change) => change.type === "remove").map((change) => change.id));
    if (removed.size) onChange({ ...graph, edges: graphEdges.filter((edge) => !removed.has(edgeId(edge))) });
  }

  return <div ref={surface} className="workflow-canvas" role="region" aria-label="Workflow canvas">
    <ReactFlow<WorkflowCanvasNode>
      nodes={[...notes, ...nodes]}
      edges={graphEdges.map((edge) => {
        const from = runNodes.get(edge.from);
        const to = runNodes.get(edge.to);
        const used = from && to && to.status !== "skipped" &&
          (from.port === edge.port || from.routes?.includes(edge.port)) &&
          (!to.active_parents || to.active_parents.includes(edge.from));
        return {
        id: edgeId(edge), source: edge.from, sourceHandle: edge.port, target: edge.to,
        type: "default", reconnectable: false, markerEnd: { type: MarkerType.ArrowClosed, color: "var(--edge)", width: 14, height: 14 },
        animated: Boolean(used && ["running", "waiting"].includes(to.status)),
        className: used ? edge.port === "error" ? "edge-error" : "edge-ran" : undefined,
      }; })}
      nodeTypes={nodeTypes}
      onInit={(flow) => { instance.current = flow; }}
      onNodesChange={updateNodes}
      onEdgesChange={updateEdges}
      onNodeClick={(_, node) => onFocusNode(node.type === "note" ? "" : node.id)}
      onNodeDoubleClick={(_, node) => node.type === "note" ? onOpenNote(noteId(node.id)!) : onOpenNode(node.id)}
      onPaneClick={() => onFocusNode("")}
      onConnect={onConnect}
      isValidConnection={(connection) => connection.source !== connection.target &&
        !graphEdges.some((edge) => edge.from === connection.source && edge.to === connection.target &&
          edge.port === (connection.sourceHandle ?? "main"))}
      onConnectEnd={(event, connection) => {
        if (!editable || connection.isValid || connection.toHandle || connection.fromHandle?.type !== "source" ||
          !(event.target instanceof Element) || !event.target.classList.contains("react-flow__pane")) return;
        const pointer = "changedTouches" in event ? event.changedTouches[0] : event;
        const position = instance.current?.screenToFlowPosition({ x: pointer.clientX, y: pointer.clientY });
        if (position && connection.fromNode) onConnectEmpty({
          id: connection.fromNode.id, port: connection.fromHandle.id ?? "main", position,
        });
      }}
      onPaneContextMenu={(event) => {
        if (!editable) return;
        event.preventDefault();
        const position = instance.current?.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        const rect = surface.current?.getBoundingClientRect();
        if (position && rect) onContext({
          left: event.clientX - rect.left,
          top: event.clientY - rect.top + (surface.current?.offsetTop ?? 0),
          position,
        });
      }}
      onDragOver={(event) => {
        if (!editable || !event.dataTransfer.types.includes("application/x-flowcraft-node")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDrop={(event) => {
        const key = event.dataTransfer.getData("application/x-flowcraft-node");
        if (!editable || !key) return;
        event.preventDefault();
        const operation = operations.find((item) => operationKey(item) === key);
        const position = instance.current?.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        if (operation && position) onDropOperation(operation, position);
      }}
      nodesDraggable={editable}
      nodesConnectable={editable}
      deleteKeyCode={editable ? ["Delete", "Backspace"] : null}
      multiSelectionKeyCode="Shift"
      selectionKeyCode="Shift"
      selectionMode={SelectionMode.Partial}
      snapToGrid
      snapGrid={[12, 12]}
      minZoom={0.25}
      maxZoom={2}
      fitView
      fitViewOptions={{ maxZoom: 1.15, padding: 0.22 }}
    >
      <Background color="var(--canvas-dot)" gap={20} size={1.3} />
      <Controls showInteractive={false} />
      {graphNodes.length > 1 && <MiniMap pannable zoomable maskColor="var(--map-mask)" nodeColor="var(--canvas-dot)" />}
    </ReactFlow>
  </div>;
}
