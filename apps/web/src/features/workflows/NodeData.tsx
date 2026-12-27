import { useState } from "react";
import { fieldLabel } from "./types";
import type { components } from "../../generated/api";

export type NodeResult = components["schemas"]["NodeRunView"];
type View = "Table" | "JSON" | "Schema";

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : { value };
}

function valueType(value: unknown) {
  return value === null ? "null" : Array.isArray(value) ? "array" : typeof value;
}

function fieldPaths(value: unknown, prefix = "", depth = 0): string[] {
  if (depth >= 4 || !value || typeof value !== "object") return [];
  return Object.entries(value).slice(0, 20).flatMap(([field, child]) => {
    if (!/^[\w-]+$/.test(field)) return [];
    const path = prefix ? `${prefix}.${field}` : field;
    return [path, ...fieldPaths(child, path, depth + 1)];
  }).slice(0, 60);
}

export function NodeData({ title, result, recordedInput, onMap, selectedPath }: {
  title: string;
  result?: NodeResult;
  recordedInput?: boolean;
  onMap?: (path: string) => void;
  selectedPath?: string;
}) {
  const [view, setView] = useState<View>("JSON");
  const [query, setQuery] = useState("");
  const data = recordedInput ? result?.input_data : result?.data;
  const hasData = recordedInput ? result?.input_recorded : data != null;
  const rows = !hasData ? [] : Array.isArray(data) ? data.map(asRecord) : [asRecord(data)];
  const matching = rows.filter((row) => !query.trim() || JSON.stringify(row).toLowerCase().includes(query.trim().toLowerCase()));
  const keys = [...new Set(matching.slice(0, 100).flatMap((row) => Object.keys(row)))];
  return <section className="node-data">
    <h3>{title}</h3>
    <div className="picker-filters" aria-label={title + " view"}>
      {(["Table", "JSON", "Schema"] as const).map((item) =>
        <button key={item} className="secondary" aria-pressed={view === item} onClick={() => setView(item)}>{item}</button>)}
    </div>
    {result?.error && !recordedInput && <p role="alert" className="notice">{String(result.error.message ?? "The step failed.")}</p>}
    {result && !recordedInput && <p>{fieldLabel(result.status)}{result.port ? " · " + result.port : ""}</p>}
    {!hasData ? <p className="inspector-empty">{result && recordedInput ? "No input was captured for this step." : "Run the saved workflow to see data here."}</p> : <>
      <label>Search {title.toLowerCase()}<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <p>{matching.length} {matching.length === 1 ? "item" : "items"}</p>
      {!matching.length ? <p>No matching items.</p> : view === "JSON"
        ? <pre>{JSON.stringify(query ? matching.slice(0, 100) : data, null, 2)}</pre>
        : view === "Schema" ? <ul>{keys.map((key) => <li key={key}><code>{key}</code> {valueType(matching.find((row) => key in row)?.[key])}</li>)}</ul>
        : <div className="table-wrap"><table><thead><tr>{keys.map((key) => <th key={key}>{key}</th>)}</tr></thead>
          <tbody>{matching.slice(0, 100).map((row, index) => <tr key={index}>{keys.map((key) =>
            <td key={key}>{row[key] === undefined ? "—" : JSON.stringify(row[key])}</td>)}</tr>)}</tbody></table></div>}
      {matching.length > 100 && <p>Showing the first 100 items.</p>}
    </>}
    {onMap && fieldPaths(data).length > 0 && <details className="map-fields">
      <summary>Map upstream fields</summary>
      {fieldPaths(data).map((path) => <button key={path} type="button" className="text-button"
        aria-pressed={selectedPath === path} onClick={() => onMap(path)}>{path}</button>)}
    </details>}
  </section>;
}
