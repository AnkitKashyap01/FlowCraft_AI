import { useState } from "react";
import { api } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage, fieldLabel } from "../workflows/types";
import type { GraphNode } from "../workflows/types";

type Page = components["schemas"]["ResourcePage"];
const parents = ["spreadsheet_id", "drive_id", "folder_id", "workbook_id", "team_id", "board_id", "site_id", "query"];

export function ResourcePicker({ workspacePath, node, field, resource, onChange }: {
  workspacePath: string;
  node: GraphNode;
  field: string;
  resource: string;
  onChange: (value: string) => void;
}) {
  const [items, setItems] = useState<Page["items"]>([]);
  const [cursor, setCursor] = useState<string | null>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const label = fieldLabel(field);
  const selectedValue = typeof node.config[field] === "string" ? node.config[field] : "";

  async function load(more: boolean) {
    setBusy(true);
    setError("");
    const params = new URLSearchParams({ resource_type: resource });
    for (const key of parents) {
      const value = node.config[key];
      if (key !== field && typeof value === "string" && value) params.set(key, value);
    }
    if (more && cursor) params.set("cursor", cursor);
    try {
      const path = workspacePath + "/connections/" + encodeURIComponent(node.connection_id ?? "") + "/resources";
      const page = await api<Page>(path + "?" + params);
      setItems((known) => more ? [...known, ...page.items.filter((item) => !known.some((row) => row.id === item.id))] : page.items);
      setCursor(page.next_cursor);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <div className="resource-picker">
    <button type="button" className="text-button" disabled={busy} onClick={() => load(false)}>
      Browse {resource.replaceAll("_", " ")}
    </button>
    {error && <small role="alert">{error}</small>}
    {cursor !== undefined && <label>Choose {label.toLowerCase()}
      <select value={items.some((item) => item.id === selectedValue) ? selectedValue : ""}
        onChange={(event) => { if (event.target.value) onChange(event.target.value); }}>
        <option value="">{items.length ? "Select a resource" : "No accessible resources"}</option>
        {items.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}
      </select>
    </label>}
    {cursor && <button type="button" className="text-button" disabled={busy} onClick={() => load(true)}>More resources</button>}
  </div>;
}
