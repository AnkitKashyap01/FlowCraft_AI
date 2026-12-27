import type { Graph } from "./types";

export function tidyLayout(graph: Graph): NonNullable<Graph["layout"]> {
  const nodes = graph.nodes ?? [];
  const ids = new Set(nodes.map((node) => node.id));
  const edges = (graph.edges ?? []).filter((edge) => ids.has(edge.from) && ids.has(edge.to));
  const layout: NonNullable<Graph["layout"]> = {};
  const remaining = new Set(ids);
  for (let column = 0; remaining.size; column += 1) {
    const ready = [...remaining].filter((id) => !edges.some((edge) => edge.to === id && remaining.has(edge.from)));
    const layer = ready.length ? ready : [...remaining];
    layer.forEach((id, row) => {
      layout[id] = { x: 48 + column * 280, y: 84 + row * 216 };
      remaining.delete(id);
    });
  }
  return layout;
}
