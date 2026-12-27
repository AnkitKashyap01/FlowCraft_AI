import { useEffect, useState } from "react";
import { api } from "../../app/api";
import { Dialog } from "../../app/ui";
import { errorMessage } from "./types";
import type { Graph, WorkflowSummary } from "./types";

type Settings = NonNullable<Graph["settings"]>;

export function WorkflowSettingsPanel({ settings, base, workflowId, editable, onApply, onClose }: {
  settings: Settings;
  base: string;
  workflowId: string;
  editable: boolean;
  onApply: (settings: Settings) => void;
  onClose: () => void;
}) {
  const [handlers, setHandlers] = useState<WorkflowSummary[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<WorkflowSummary[]>(base + "/error-handlers").then((items) => {
      if (active) setHandlers(items.filter((item) => item.id !== workflowId));
    }).catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [base, workflowId]);
  return <Dialog title="Workflow settings" onClose={onClose}>
    <form className="dialog-body stack" onSubmit={(event) => {
      event.preventDefault();
      if (!editable) return;
      const data = new FormData(event.currentTarget);
      const timezone = String(data.get("timezone") ?? "").trim();
      const timeout = Number(data.get("timeout"));
      try {
        if (timezone) new Intl.DateTimeFormat(undefined, { timeZone: timezone });
      } catch { setError("Enter an IANA timezone such as Asia/Kolkata."); return; }
      onApply({
        timezone: timezone || null,
        timeout_seconds: timeout || null,
        error_workflow_id: String(data.get("handler") ?? "") || null,
        execution_data: data.get("retention") as Settings["execution_data"],
      });
    }}>
      <label>Workflow timezone<input name="timezone" defaultValue={settings.timezone ?? ""} readOnly={!editable}
        placeholder="Use Schedule Trigger timezone" /></label>
      <label>Run timeout in seconds<input name="timeout" type="number" min={1} step={1}
        defaultValue={settings.timeout_seconds ?? ""} readOnly={!editable} placeholder="Use worker defaults" /></label>
      <label>Error workflow<select name="handler" defaultValue={settings.error_workflow_id ?? ""} disabled={!editable}>
        <option value="">None</option>
        {settings.error_workflow_id && !handlers.some((item) => item.id === settings.error_workflow_id) &&
          <option value={settings.error_workflow_id}>Saved error workflow</option>}
        {handlers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select><small>Runs on published failures. The handler needs a published Manual Trigger.</small></label>
      <label>Keep reusable execution data<select name="retention" defaultValue={settings.execution_data ?? "all"} disabled={!editable}>
        <option value="all">All executions</option>
        <option value="failed_only">Failed executions only</option>
        <option value="none">Summary and events only</option>
      </select></label>
      {error && <p role="alert" className="notice">{error}</p>}
      {editable && <button type="submit">Apply settings to draft</button>}
    </form>
  </Dialog>;
}
