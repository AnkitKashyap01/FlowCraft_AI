import { useEffect, useState } from "react";
import { api } from "../../app/api";
import { ReviewerPicker } from "../approvals/ReviewerPicker";
import { ConnectionSelect } from "../connections/ConnectionSelect";
import type { components } from "../../generated/api";
import { errorMessage, fieldLabel } from "./types";
import type { Operation } from "./types";

type Tool = {
  node_type: string;
  operation: string;
  connection_id?: string | null;
  require_approval?: boolean;
  reviewer_user_ids?: string[];
};

const key = (type: string, operation: string) => `${type}:${operation}`;
const label = (op: Operation) => `${op.label} · ${fieldLabel(op.operation ?? "")}`;

export function AgentModel({ workspacePath }: { workspacePath: string }) {
  const [model, setModel] = useState<string | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<components["schemas"]["ModelStatus"]>(workspacePath + "/ai/model")
      .then((value) => { if (active) setModel(value.model); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [workspacePath]);
  return <p>{error || (model === undefined ? "Loading model…" : model ?? "Model setup required. Configure the server’s language model provider.")}</p>;
}

export function AgentTools({ value, operations, workspacePath, editable, onChange }: {
  value: unknown;
  operations: Operation[];
  workspacePath: string;
  editable: boolean;
  onChange: (tools: Tool[]) => void;
}) {
  const [selection, setSelection] = useState("");
  const available = operations.filter((op) =>
    op.category === "connector" && op.version === 1 && op.operation && op.credential_type);
  const tools = Array.isArray(value) ? value.filter((item): item is Tool =>
    Boolean(item && typeof item.node_type === "string" && typeof item.operation === "string")) : [];
  const update = (index: number, patch: Partial<Tool>) =>
    onChange(tools.map((tool, position) => position === index ? { ...tool, ...patch } : tool));
  const selected = available.find((op) => key(op.node_type, op.operation!) === selection);
  return <div className="agent-tools">
    {!tools.length && <p>No tools granted.</p>}
    {tools.map((tool, index) => {
      const operation = available.find((op) => key(op.node_type, op.operation!) === key(tool.node_type, tool.operation));
      return <fieldset key={index} className="agent-tool">
        <legend>{operation ? label(operation) : fieldLabel(tool.operation)}</legend>
        {operation?.credential_type && <ConnectionSelect workspacePath={workspacePath}
          provider={operation.credential_type} value={tool.connection_id ?? ""} editable={editable}
          onChange={(id) => update(index, { connection_id: id || null })} />}
        {operation?.access !== "read" && <>
          <label className="agent-check"><input type="checkbox" checked={tool.require_approval !== false}
            disabled={!editable} onChange={(event) => update(index, { require_approval: event.target.checked })} />
            Require approval for writes</label>
          {tool.require_approval !== false && <>
            <ReviewerPicker workspacePath={workspacePath} editable={editable} value={tool.reviewer_user_ids}
              onChange={(ids) => update(index, { reviewer_user_ids: ids })} />
            {!tool.reviewer_user_ids?.length && <small>The run initiator reviews by default.</small>}
          </>}
        </>}
        {editable && <button type="button" className="text-button" onClick={() => onChange(tools.filter((_, i) => i !== index))}>Remove tool</button>}
      </fieldset>;
    })}
    {editable && <div className="agent-tool-picker">
      <label>Tool operation<select value={selection} onChange={(event) => setSelection(event.target.value)}>
        <option value="">Choose an operation</option>
        {available.map((op) => <option key={key(op.node_type, op.operation!)}
          value={key(op.node_type, op.operation!)}>{label(op)}</option>)}
      </select></label>
      <button type="button" className="secondary" disabled={!selected} onClick={() => {
        if (!selected?.operation) return;
        onChange([...tools, { node_type: selected.node_type, operation: selected.operation, require_approval: true }]);
        setSelection("");
      }}>Add tool</button>
    </div>}
  </div>;
}

const outputTypes = ["string", "number", "integer", "boolean", "object", "array", "null"];

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

export function AgentInput({ value, editable, onChange }: {
  value: unknown;
  editable: boolean;
  onChange: (value: Record<string, unknown>) => void;
}) {
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const fields = record(value);
  const field = name.trim();
  if (typeof fields.$ref === "string") return <p>Mapped from <code>{fields.$ref}</code>.</p>;
  return <div className="agent-input">
    {Object.entries(fields).map(([id, data]) => <div className="agent-output-field" key={id}>
      <code>{id}</code>
      {typeof data === "string" ? <input aria-label={`Value for ${id}`} readOnly={!editable} value={data}
        onChange={(event) => onChange({ ...fields, [id]: event.target.value })} />
        : <span>{JSON.stringify(data)}</span>}
      {editable && <button type="button" className="text-button" aria-label={`Remove input field ${id}`}
        onClick={() => { const { [id]: _, ...remaining } = fields; onChange(remaining); }}>Remove</button>}
    </div>)}
    {editable && <div className="agent-tool-picker">
      <label>Input field name<input value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label>Input field value<input value={text} onChange={(event) => setText(event.target.value)} /></label>
      <button type="button" className="secondary" disabled={!field || field === "$ref" || Object.hasOwn(fields, field)}
        onClick={() => { onChange({ ...fields, [field]: text }); setName(""); setText(""); }}>Add input field</button>
      {value === undefined && <button type="button" className="text-button" onClick={() => onChange({})}>Use empty input</button>}
    </div>}
  </div>;
}

export function AgentOutput({ value, editable, onChange }: {
  value: unknown;
  editable: boolean;
  onChange: (value: Record<string, unknown>) => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState("string");
  const schema = record(value);
  const properties = record(schema.properties);
  const required = Array.isArray(schema.required) ? schema.required as unknown[] : [];
  const setFields = (fields: Record<string, unknown>, requiredFields: unknown[]) =>
    onChange({ ...schema, type: "object", properties: fields, required: requiredFields });
  const field = name.trim();
  return <div className="agent-output">
    {Object.entries(properties).map(([id, property]) => <div key={id} className="agent-output-field">
      <code>{id}</code><span>{String(record(property).type ?? "Custom")}</span>
      <label className="agent-check"><input type="checkbox" checked={required.includes(id)} disabled={!editable}
        onChange={(event) => setFields(properties, event.target.checked ? [...required, id] : required.filter((item) => item !== id))} />
        Required</label>
      {editable && <button type="button" className="text-button" aria-label={`Remove output field ${id}`}
        onClick={() => { const { [id]: _, ...remaining } = properties; setFields(remaining, required.filter((item) => item !== id)); }}>Remove</button>}
    </div>)}
    {editable && <div className="agent-tool-picker">
      <label>Output field name<input value={name} onChange={(event) => setName(event.target.value)} /></label>
      <label>Field type<select value={kind} onChange={(event) => setKind(event.target.value)}>
        {outputTypes.map((type) => <option key={type} value={type}>{fieldLabel(type)}</option>)}
      </select></label>
      <button type="button" className="secondary" disabled={!field || Object.hasOwn(properties, field)} onClick={() => {
        setFields({ ...properties, [field]: { type: kind } }, [...required, field]);
        setName("");
      }}>Add output field</button>
    </div>}
  </div>;
}
