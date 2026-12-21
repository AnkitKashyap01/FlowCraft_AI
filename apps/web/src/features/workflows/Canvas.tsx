import { useLayoutEffect } from "react";
import {
  Background, Controls, Handle, Position, ReactFlow, useUpdateNodeInternals,
} from "@xyflow/react";
import type {
  Connection, EdgeChange, Node as CanvasNode, NodeChange, NodeProps, NodeTypes,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { fieldLabel, getOperation, portsFor } from "./types";
import type { Graph, GraphEdge, Operation } from "./types";

type FlowNode = CanvasNode<{
  label: string;
  action?: string | null;
  ports: string[];
  trigger: boolean;
  blocked: boolean;
}, "flowcraft">;

function CardNode({ id, data, selected }: NodeProps<FlowNode>) {
  const updateNodeInternals = useUpdateNodeInternals();
  const portSignature = data.ports.join(",");
  useLayoutEffect(() => {
    updateNodeInternals(id);
  }, [data.blocked, data.trigger, id, portSignature, updateNodeInternals]);
  return <div className={`flow-node${selected ? " selected" : ""}`}>
    {!data.trigger && <Handle type="target" position={Position.Left} />}
    <strong>{data.label}</strong>
    {data.action && <span>{fieldLabel(data.action)}</span>}
    {data.blocked && <small>Needs setup</small>}
    <div className="node-ports">
      {data.ports.map((port) => <div key={port} className="node-port">
        <span>{port}</span>
        <Handle id={port} type="source" position={Position.Right} />
      </div>)}
    </div>
  </div>;
}

const nodeTypes = { flowcraft: CardNode } satisfies NodeTypes;
export const edgeId = (edge: GraphEdge) => `${edge.from}/${edge.port}/${edge.to}`;

type Props = {
  graph: Graph;
  operations: Operation[];
  selectedId: string;
  blockedIds: Set<string>;
  editable: boolean;
  onChange: (graph: Graph) => void;
  onSelect: (id: string) => void;
  onConnect: (connection: Connection) => void;
};

export function Canvas({
  graph, operations, selectedId, blockedIds, editable, onChange, onSelect, onConnect,
}: Props) {
  const graphNodes = graph.nodes ?? [];
  const graphEdges = graph.edges ?? [];
  const nodes: FlowNode[] = graphNodes.map((node, index) => {
    const operation = getOperation(operations, node);
    return {
      id: node.id,
      type: "flowcraft",
      position: graph.layout?.[node.id] ?? { x: 32 + index * 220, y: 80 },
      selected: selectedId === node.id,
      data: {
        label: operation?.label ?? fieldLabel(node.type),
        action: node.operation,
        ports: portsFor(operation, node),
        trigger: operation?.category === "trigger",
        blocked: blockedIds.has(node.id),
      },
    };
  });

  function updateNodes(changes: NodeChange<FlowNode>[]) {
    if (!editable) return;
    let layout = { ...graph.layout };
    const removed = new Set<string>();
    let changed = false;
    for (const change of changes) {
      if (change.type === "remove") {
        removed.add(change.id);
        const { [change.id]: _position, ...rest } = layout;
        layout = rest;
        changed = true;
      }
      if (change.type === "position" && change.position) {
        layout[change.id] = change.position;
        changed = true;
      }
    }
    if (changed) onChange({
      ...graph, layout,
      nodes: graphNodes.filter((node) => !removed.has(node.id)),
      edges: graphEdges.filter((edge) => !removed.has(edge.from) && !removed.has(edge.to)),
    });
  }

  function updateEdges(changes: EdgeChange[]) {
    if (!editable) return;
    const removed = new Set(changes.filter((change) => change.type === "remove").map((change) => change.id));
    if (removed.size) onChange({ ...graph, edges: graphEdges.filter((edge) => !removed.has(edgeId(edge))) });
  }

  return <div className="workflow-canvas" aria-label="Workflow canvas">
    <ReactFlow
      nodes={nodes}
      edges={graphEdges.map((edge) => ({
        id: edgeId(edge), source: edge.from, sourceHandle: edge.port, target: edge.to,
        type: "smoothstep", reconnectable: false,
      }))}
      nodeTypes={nodeTypes}
      onNodesChange={updateNodes}
      onEdgesChange={updateEdges}
      onNodeClick={(_, node) => onSelect(node.id)}
      onConnect={onConnect}
      nodesDraggable={editable}
      nodesConnectable={editable}
      deleteKeyCode={editable ? ["Delete", "Backspace"] : null}
      minZoom={0.1}
      fitView
    >
      <Background color="#ccd1e2" gap={18} />
      <Controls showInteractive={false} />
    </ReactFlow>
  </div>;
}
