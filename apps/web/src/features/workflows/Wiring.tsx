import { useState } from "react";
import type { Connection } from "@xyflow/react";
import { edgeId } from "./Canvas";
import { getOperation, portsFor } from "./types";
import type { Graph, Operation } from "./types";

export function Wiring({ graph, operations, connect, remove, editable }: {
  graph: Graph;
  operations: Operation[];
  connect: (connection: Connection) => void;
  remove: (id: string) => void;
  editable: boolean;
}) {
  const [sourceId, setSourceId] = useState("");
  const [portId, setPortId] = useState("");
  const [targetId, setTargetId] = useState("");
  const nodes = graph.nodes ?? [];
  const source = nodes.find((node) => node.id === sourceId);
  const ports = source ? portsFor(getOperation(operations, source), source) : [];
  const targets = nodes.filter((node) => node.id !== sourceId && getOperation(operations, node)?.category !== "trigger");
  const target = targets.find((node) => node.id === targetId);
  const port = ports.includes(portId) ? portId : ports[0] ?? "";
  const edges = graph.edges ?? [];
  return <details className="wiring">
    <summary>Connections between nodes</summary>
    {editable && <form className="wire-form" onSubmit={(event) => {
      event.preventDefault();
      if (source && target && port) connect({ source: source.id, sourceHandle: port, target: target.id, targetHandle: null });
    }}>
      <label>From node<select value={source?.id ?? ""} onChange={(event) => setSourceId(event.target.value)}>
        <option value="">Choose a node</option>
        {nodes.map((node) => <option key={node.id} value={node.id}>{node.id}</option>)}
      </select></label>
      <label>Output port<select value={port} onChange={(event) => setPortId(event.target.value)}>
        {!ports.length && <option value="">Choose an output</option>}
        {ports.map((item) => <option key={item}>{item}</option>)}
      </select></label>
      <label>To node<select value={target?.id ?? ""} onChange={(event) => setTargetId(event.target.value)}>
        <option value="">Choose a node</option>
        {targets.map((node) => <option key={node.id} value={node.id}>{node.id}</option>)}
      </select></label>
      <button disabled={!source || !target || !port}>Connect nodes</button>
    </form>}
    {!edges.length && <p>No nodes connected.</p>}
    <ul className="wire-list">{edges.map((edge) => <li key={edgeId(edge)}>
      <span>{edge.from} <code>{edge.port}</code> → {edge.to}</span>
      {editable && <button type="button" className="text-button" onClick={() => remove(edgeId(edge))}>Remove connection</button>}
    </li>)}</ul>
  </details>;
}
