import type { Graph } from "./types";

export function downloadWorkflow(name: string, graph: Graph) {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ name, graph }, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = (name.replace(/[^\p{L}\p{N}_-]+/gu, "-").replace(/^-|-$/g, "") || "workflow") + ".json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function readWorkflow(text: string): Graph {
  const json: unknown = JSON.parse(text);
  if (!record(json)) throw new Error("Choose a FlowCraft workflow JSON file.");
  const candidate = record(json.graph) ? json.graph : json;
  const nodes = candidate.nodes ?? [];
  const edges = candidate.edges ?? [];
  const layout = candidate.layout ?? {};
  const pinned_data = candidate.pinned_data ?? {};
  const notes = candidate.notes ?? {};
  const settings = candidate.settings ?? {};
  if ((candidate.schema_version !== undefined && candidate.schema_version !== 1) ||
    !Array.isArray(nodes) || nodes.length > 100 || !nodes.every((node) =>
      record(node) && typeof node.id === "string" && typeof node.type === "string" &&
      typeof node.version === "number" && record(node.config) &&
      (node.display_name == null || typeof node.display_name === "string") &&
      (node.disabled === undefined || typeof node.disabled === "boolean")) ||
    !Array.isArray(edges) || !edges.every((edge) => record(edge) &&
      typeof edge.from === "string" && typeof edge.to === "string" && typeof edge.port === "string") ||
    !record(layout) || !Object.values(layout).every((position) =>
      record(position) && typeof position.x === "number" && typeof position.y === "number") ||
    !record(pinned_data) || !record(settings) ||
    !record(notes) || !Object.values(notes).every((note) => record(note) && typeof note.x === "number" &&
      typeof note.y === "number" && (note.text === undefined || typeof note.text === "string") &&
      (note.color === undefined || ["amber", "mint", "blue", "rose"].includes(String(note.color)))) ||
    !("nodes" in candidate || "edges" in candidate || "schema_version" in candidate)) {
    throw new Error("The file must contain a valid FlowCraft graph with at most 100 steps.");
  }
  return { schema_version: 1, nodes, edges, layout, pinned_data, notes, settings } as Graph;
}
