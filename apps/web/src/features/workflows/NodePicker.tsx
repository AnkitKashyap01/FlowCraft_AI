import { useEffect, useRef, useState } from "react";
import { Icon } from "../../app/ui";
import type { IconName } from "../../app/ui";
import { fieldLabel } from "./types";
import type { Operation } from "./types";

const categories = [
  ["trigger", "Triggers"], ["ai", "AI"], ["action", "Actions"], ["data", "Data"], ["flow", "Flow control"], ["core", "Core"],
] as const;
type Category = typeof categories[number][0];
export const nodeCategory = (item?: Operation): Category => {
  if (item?.category === "trigger") return "trigger";
  if (item?.node_type === "ai_agent") return "ai";
  if (item?.category === "connector") return "action";
  if (item?.node_type === "set_fields" || item?.node_type === "code") return "data";
  return item?.category === "control" ? "flow" : "core";
};
export const nodeIcons: Record<Category, IconName> = {
  trigger: "bolt", ai: "spark", action: "key", data: "code", flow: "flow", core: "layers",
};
export const operationKey = (operation: Operation) => [operation.node_type, operation.operation ?? "", operation.version].join(":");
const operationName = (item: Operation) => item.operation ? `${item.label} · ${fieldLabel(item.operation)}` : item.label;
const storageKey = "flowcraft.recent-nodes";

function matches(text: string, query: string) {
  return query.trim().toLowerCase().split(/\s+/).every((word) => {
    if (text.includes(word)) return true;
    if (word.length < 3) return false;
    let index = 0;
    for (const character of text) if (character === word[index]) index += 1;
    return index === word.length;
  });
}

export function rememberOperation(operation: Operation) {
  const key = operationKey(operation);
  const seen = (localStorage.getItem(storageKey) ?? "").split(",");
  localStorage.setItem(storageKey, [key, ...seen.filter((item) => item && item !== key)].slice(0, 5).join(","));
}

export function NodePicker({ operations, first, connecting, onChoose, onClose }: {
  operations: Operation[]; first: boolean; connecting: boolean; onChoose: (operation: Operation) => void; onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<Category | "all">(first ? "trigger" : "all");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const result = operations.filter((item) => (!connecting || item.category !== "trigger") &&
    (category === "all" || nodeCategory(item) === category) &&
    matches(`${operationName(item)} ${item.node_type}`.toLowerCase(), query));
  const recent = (localStorage.getItem(storageKey) ?? "").split(",");
  if (!query.trim()) result.sort((a, b) => (recent.includes(operationKey(b)) ? 1 : 0) - (recent.includes(operationKey(a)) ? 1 : 0));
  const highlighted = result[Math.min(active, result.length - 1)];
  useEffect(() => {
    const previous = document.activeElement;
    input.current?.focus();
    return () => { if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);

  return <aside className="node-picker" aria-label="Node picker" onKeyDown={(event) => {
    if (event.key === "Escape") { event.preventDefault(); onClose(); }
  }}>
    <div className="inspector-heading"><div><h2>{connecting ? "Connect a step" : first ? "Add a trigger" : "Add a step"}</h2>
      <p>{connecting ? "Choose what happens after this step." : "Search or browse the node library."}</p></div>
      <button className="icon-button text-button" aria-label="Close node picker" onClick={onClose}><Icon name="close" /></button>
    </div>
    <label className="search-field picker-search"><span className="sr-only">Search nodes</span><Icon name="search" />
      <input ref={input} type="search" placeholder="Search nodes…" value={query} onChange={(event) => { setQuery(event.target.value); setActive(0); }}
        onKeyDown={(event) => {
          if ((event.key === "ArrowDown" || event.key === "ArrowUp") && result.length) {
            event.preventDefault();
            const index = Math.max(0, Math.min(result.length - 1, active + (event.key === "ArrowDown" ? 1 : -1)));
            setActive(index);
            list.current?.children[index]?.scrollIntoView({ block: "nearest" });
          }
          if (event.key === "Enter" && highlighted) { event.preventDefault(); onChoose(highlighted); }
        }} />
    </label>
    <div className="picker-filters" aria-label="Node category">
      <button className="secondary" aria-pressed={category === "all"} onClick={() => { setCategory("all"); setActive(0); }}>All</button>
      {categories.filter(([id]) => !connecting || id !== "trigger").map(([id, label]) =>
        <button key={id} className="secondary" aria-pressed={category === id} onClick={() => { setCategory(id); setActive(0); }}>{label}</button>)}
    </div>
    <div className="picker-results" ref={list}>
      {result.length ? result.map((item) => <button key={operationKey(item)} className="picker-result"
        data-highlighted={item === highlighted || undefined} draggable onDragStart={(event) => {
          event.dataTransfer.setData("application/x-flowcraft-node", operationKey(item));
          event.dataTransfer.effectAllowed = "copy";
        }} onClick={() => onChoose(item)}>
        <span className={`row-icon node-color-${nodeCategory(item)}`}><Icon name={nodeIcons[nodeCategory(item)]} /></span>
        <span><strong>{operationName(item)}</strong><small>{categories.find(([id]) => id === nodeCategory(item))?.[1]}</small></span>
        <Icon name="chevron" size={14} />
      </button>) : <p role="status" className="empty-state">No nodes match your search.</p>}
    </div>
  </aside>;
}
