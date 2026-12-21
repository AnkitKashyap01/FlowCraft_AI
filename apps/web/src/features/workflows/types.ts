import type { components } from "../../generated/api";

type Schemas = components["schemas"];
export type Workflow = Schemas["WorkflowView"];
export type WorkflowSummary = Schemas["WorkflowSummary"];
export type WorkflowVersion = Schemas["VersionView"];
export type Graph = Workflow["graph"];
export type GraphNode = NonNullable<Graph["nodes"]>[number];
export type GraphEdge = NonNullable<Graph["edges"]>[number];
export type Operation = Schemas["OperationView"];
export type ValidationReport = Schemas["ValidationReport"];

export function getOperation(operations: Operation[], node: GraphNode) {
  return operations.find((operation) =>
    operation.node_type === node.type && operation.version === node.version &&
    (operation.operation ?? null) === (node.operation ?? null)
  );
}

export function portsFor(operation: Operation | undefined, node: GraphNode): string[] {
  const branches = node.config.branches;
  return node.type === "parallel_split" && Array.isArray(branches)
    ? branches.filter((branch): branch is string => typeof branch === "string")
    : operation?.ports ?? [];
}

export function fieldLabel(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (character) => character.toUpperCase());
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "The workflow request failed.";
}
