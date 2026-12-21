import { useEffect, useState } from "react";
import { api } from "../../app/api";
import { errorMessage, fieldLabel } from "../workflows/types";
import type { ConnectionView } from "./ConnectionsPanel";

export function ConnectionSelect({ workspacePath, provider, value, editable, onChange }: {
  workspacePath: string;
  provider: string;
  value: string;
  editable: boolean;
  onChange: (value: string) => void;
}) {
  const [connections, setConnections] = useState<ConnectionView[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!editable) return;
    let active = true;
    api<ConnectionView[]>(workspacePath + "/connections")
      .then((rows) => { if (active) setConnections(rows.filter((row) => row.kind === provider)); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [editable, provider, workspacePath]);

  return <label>Connection
    <select disabled={!editable} value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">Select a {fieldLabel(provider)} connection</option>
      {value && !connections.some((item) => item.id === value) && <option value={value}>Unavailable connection</option>}
      {connections.map((item) => <option key={item.id} value={item.id}>
        {item.label}{item.status !== "ready" ? " · " + fieldLabel(item.status) : ""}
      </option>)}
    </select>
    {error && <small role="alert">{error}</small>}
    {editable && !error && !connections.length && <small>Add an account in Connections.</small>}
  </label>;
}
