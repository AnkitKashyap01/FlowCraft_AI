import type { Graph } from "./types";

export function downloadWorkflow(name: string, graph: Graph) {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ name, graph }, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = (name.replace(/[^\p{L}\p{N}_-]+/gu, "-").replace(/^-|-$/g, "") || "workflow") + ".json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const MAX_WORKFLOW_NODES = 100;
const NOTE_COLORS = ["amber", "mint", "blue", "rose"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isWorkflowNode(value: unknown): boolean {
  return isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.type === "string" &&
    typeof value.version === "number" &&
    isRecord(value.config) &&
    (value.display_name == null || typeof value.display_name === "string") &&
    (value.disabled === undefined || typeof value.disabled === "boolean");
}

function isWorkflowEdge(value: unknown): boolean {
  return isRecord(value) &&
    typeof value.from === "string" &&
    typeof value.to === "string" &&
    typeof value.port === "string";
}

function isPosition(value: unknown): value is Record<string, unknown> {
  return isRecord(value) && typeof value.x === "number" && typeof value.y === "number";
}

function isCanvasNote(value: unknown): boolean {
  return isPosition(value) &&
    (value.text === undefined || typeof value.text === "string") &&
    (value.color === undefined || NOTE_COLORS.includes(String(value.color)));
}

export function readWorkflow(text: string): Graph {
  const payload: unknown = JSON.parse(text);
  if (!isRecord(payload)) throw new Error("Choose a FlowCraft workflow JSON file.");
  const candidate = isRecord(payload.graph) ? payload.graph : payload;
  const nodes = candidate.nodes ?? [];
  const edges = candidate.edges ?? [];
  const layout = candidate.layout ?? {};
  const pinnedData = candidate.pinned_data ?? {};
  const notes = candidate.notes ?? {};
  const settings = candidate.settings ?? {};
  const hasGraphFields = "nodes" in candidate || "edges" in candidate || "schema_version" in candidate;
  const hasSupportedVersion = candidate.schema_version === undefined || candidate.schema_version === 1;

  if (
    !hasGraphFields ||
    !hasSupportedVersion ||
    !Array.isArray(nodes) ||
    nodes.length > MAX_WORKFLOW_NODES ||
    !nodes.every(isWorkflowNode) ||
    !Array.isArray(edges) ||
    !edges.every(isWorkflowEdge) ||
    !isRecord(layout) ||
    !Object.values(layout).every(isPosition) ||
    !isRecord(pinnedData) ||
    !isRecord(settings) ||
    !isRecord(notes) ||
    !Object.values(notes).every(isCanvasNote)
  ) {
    throw new Error(`The file must contain a valid FlowCraft graph with at most ${MAX_WORKFLOW_NODES} steps.`);
  }
  return { schema_version: 1, nodes, edges, layout, pinned_data: pinnedData, notes, settings } as Graph;
}
