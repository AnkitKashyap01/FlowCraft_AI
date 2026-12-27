import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ReviewerPicker } from "../approvals/ReviewerPicker";
import { ConnectionSelect } from "../connections/ConnectionSelect";
import { ResourcePicker } from "../connections/ResourcePicker";
import { AgentInput, AgentModel, AgentOutput, AgentTools } from "./AgentSettings";
import { fieldLabel, getOperation } from "./types";
import type { Graph, GraphNode, Operation } from "./types";

type Schema = {
  type?: string;
  default?: unknown;
  enum?: string[];
  anyOf?: Schema[];
  properties?: Record<string, Schema>;
  required?: string[];
  $ref?: string;
};

function literalSchema(schema: Schema): Schema {
  const literal = schema.anyOf?.filter((option) => !option.$ref && option.type !== "null");
  return literal?.length === 1 ? { ...literal[0], default: schema.default } : schema;
}

function mappedValue(value: unknown): string | undefined {
  if (typeof value === "object" && value && "$ref" in value && typeof value.$ref === "string") {
    return value.$ref;
  }
}

function JsonField({ label, value, editable, onChange }: {
  label: string;
  value: unknown;
  editable: boolean;
  onChange: (value: unknown) => void;
}) {
  const [text, setText] = useState(value === undefined ? "" : JSON.stringify(value, null, 2));
  const [badJson, setBadJson] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (document.activeElement === area.current) return;
    setText(value === undefined ? "" : JSON.stringify(value, null, 2));
    setBadJson(false);
  }, [value]);
  return <label>{label}
    <textarea ref={area} value={text} spellCheck={false} rows={3} readOnly={!editable}
      aria-invalid={badJson} onChange={(event) => {
        const raw = event.target.value;
        setText(raw);
        try {
          onChange(raw.trim() ? JSON.parse(raw) : undefined);
          setBadJson(false);
        } catch {
          onChange(raw);
          setBadJson(true);
        }
      }} />
    {badJson && <small>Enter valid JSON.</small>}
  </label>;
}

function Field({
  label, value, schema, references, editable, onChange, mappingPath,
}: {
  label: string;
  value: unknown;
  schema: Schema;
  references: string[];
  editable: boolean;
  onChange: (value: unknown) => void;
  mappingPath?: string;
}) {
  const reference = mappedValue(value);
  const [mode, setMode] = useState(reference === undefined ? "value" : "mapping");
  const literal = literalSchema(schema);
  const listId = "options-" + label.replace(/[^a-zA-Z0-9]/g, "");
  const mapping = mode === "mapping" || reference !== undefined;
  return <div className="node-field">
    {mapping ? <label>{label} mapping
      <input list={listId} readOnly={!editable} value={reference ?? ""} placeholder="input.field"
        onChange={(event) => onChange({ $ref: event.target.value })} />
      <datalist id={listId}>{references.map((item) => <option key={item} value={item} />)}</datalist>
    </label>
      : literal.enum ? <label>{label}
        <select disabled={!editable} value={typeof value === "string" ? value : String(literal.default ?? "")}
          onChange={(event) => onChange(event.target.value || undefined)}>
          <option value="">Choose a value</option>
          {literal.enum.map((item) => <option key={item} value={item}>{item}</option>)}
        </select>
      </label>
      : literal.type === "string" || literal.type === "number" || literal.type === "integer"
        ? <label>{label}
          <input type={literal.type === "string" ? "text" : "number"} readOnly={!editable}
            value={typeof value === "string" || typeof value === "number" ? value : ""}
            placeholder={literal.default === undefined ? undefined : String(literal.default)}
            onChange={(event) => {
              const input = event.target.value;
              onChange(input === "" ? undefined : literal.type === "string" ? input : Number(input));
            }} />
        </label>
        : <JsonField label={label} value={value} editable={editable} onChange={onChange} />}
    {editable && <button type="button" className="text-button mapping-toggle" onClick={() => {
      onChange(undefined);
      setMode(mapping ? "value" : "mapping");
    }}>{mapping ? `Use a value for ${label}` : `Map ${label}`}</button>}
    {editable && mappingPath && <button type="button" className="text-button mapping-toggle"
      onClick={() => { setMode("mapping"); onChange({ $ref: mappingPath }); }}>Use selected input for {label}</button>}
  </div>;
}

function upstreamOutputs(graph: Graph, nodeId: string, operations: Operation[]) {
  const edges = graph.edges ?? [];
  const nodes = graph.nodes ?? [];
  const seen = new Set([nodeId]);
  const pending = [nodeId];
  const outputs = [];
  while (pending.length) {
    const current = pending.pop();
    for (const edge of edges.filter((item) => item.to === current)) {
      if (seen.has(edge.from)) continue;
      seen.add(edge.from);
      pending.push(edge.from);
      const node = nodes.find((item) => item.id === edge.from);
      if (!node) continue;
      const operation = getOperation(operations, node);
      const schema = (node.type === "ai_agent" ? node.config.output_schema : operation?.output_schema) as Schema | undefined;
      const fields = edge.port === "error" ? ["code", "message", "retryable"] : Object.keys(schema?.properties ?? {});
      outputs.push(...fields.map((field) => node.id + "." + field));
    }
  }
  return outputs.sort();
}

export function NodeSettings({ graph, node, operation, operations, editable, onChange, onRemove, signingField, workspacePath, mappingPath, requirements }: {
  graph: Graph;
  node: GraphNode;
  operation: Operation | undefined;
  operations: Operation[];
  editable: boolean;
  onChange: (node: GraphNode) => void;
  onRemove: () => void;
  signingField?: ReactNode;
  workspacePath: string;
  mappingPath?: string;
  requirements?: { field?: string | null; message: string }[];
}) {
  const schema = operation?.input_schema as Schema | undefined;
  const references = upstreamOutputs(graph, node.id, operations);
  const credential = operation?.credential_type;
  const needsCredential = credential && (node.type !== "http_request" || node.config.auth !== "none");
  const savedCredential = needsCredential && typeof credential === "string";
  const fields = Object.entries(schema?.properties ?? {});
  const setConfig = (name: string, value: unknown) => {
    const config = { ...node.config };
    if (value === undefined) delete config[name];
    else config[name] = value;
    onChange({ ...node, config });
  };
  const renderField = ([name, field]: [string, Schema]) => <div key={name}>
    <Field label={fieldLabel(name)} schema={field} value={node.config[name]} references={references}
      editable={editable} mappingPath={mappingPath} onChange={(value) => setConfig(name, value)} />
    {editable && savedCredential && node.connection_id && operation?.resource_pickers[name] && mappedValue(node.config[name]) === undefined &&
      <ResourcePicker workspacePath={workspacePath} node={node} field={name} resource={operation.resource_pickers[name]}
        onChange={(value) => setConfig(name, value)} />}
  </div>;
  const agent = node.type === "ai_agent";
  return <div className="node-config">
    <p className="node-id">{operation?.label ?? fieldLabel(node.type)} · {node.id}</p>
    <label>Step name<input maxLength={120} readOnly={!editable} value={node.display_name ?? ""}
      placeholder={operation?.label ?? fieldLabel(node.type)} onChange={(event) =>
        onChange({ ...node, display_name: event.target.value || null })}
      onBlur={() => {
        if (node.display_name && node.display_name !== node.display_name.trim()) {
          onChange({ ...node, display_name: node.display_name.trim() || null });
        }
      }} /></label>
    {requirements?.length ? <ul className="node-requirements">{requirements.map((issue, index) =>
      <li key={index}>{issue.field && <strong>{fieldLabel(issue.field)} · </strong>}{issue.message}</li>)}</ul> : null}
    {savedCredential && <ConnectionSelect workspacePath={workspacePath} provider={credential} value={node.connection_id ?? ""}
      editable={editable} onChange={(value) => onChange({ ...node, connection_id: value || null })} />}

    {signingField}
    {node.type === "approval" && <ReviewerPicker workspacePath={workspacePath} value={node.config.reviewer_user_ids}
      editable={editable} onChange={(value) => onChange({ ...node, config: { ...node.config, reviewer_user_ids: value } })} />}
    {agent ? <>
      <section className="agent-section"><h4>Task</h4>{fields.filter(([key]) => key === "task").map(renderField)}
        <AgentInput value={node.config.input} editable={editable} onChange={(value) => setConfig("input", value)} />
        {editable && mappingPath && <button type="button" className="text-button"
          onClick={() => setConfig("input", { $ref: mappingPath })}>Map selected output to Agent input</button>}
        <details><summary>Advanced input and mappings</summary>{fields.filter(([key]) => key === "input").map(renderField)}</details>
      </section>
      <section className="agent-section"><h4>Model</h4><AgentModel workspacePath={workspacePath} />
        <details><summary>Execution limits</summary>{fields.filter(([key]) => ["max_steps", "timeout_seconds"].includes(key)).map(renderField)}</details>
      </section>
      <section className="agent-section"><h4>Tools</h4>
        {(node.config.tools === undefined || Array.isArray(node.config.tools)) &&
          <AgentTools value={node.config.tools} operations={operations} workspacePath={workspacePath}
            editable={editable} onChange={(value) => setConfig("tools", value)} />}
        <details><summary>Advanced tool configuration</summary>{fields.filter(([key]) => key === "tools").map(renderField)}</details>
      </section>
      <section className="agent-section"><h4>Output</h4>
        <AgentOutput value={node.config.output_schema} editable={editable} onChange={(value) => setConfig("output_schema", value)} />
        <details><summary>JSON Schema</summary>
          <JsonField label="Output schema" value={node.config.output_schema}
            editable={editable} onChange={(value) => setConfig("output_schema", value)} />
        </details>
      </section>
    </> : fields.filter(([name]) => (!signingField || name !== "signing_connection_id") &&
      (node.type !== "approval" || name !== "reviewer_user_ids")).map(renderField)}
    {editable && <button type="button" className="secondary" onClick={onRemove}>Remove node</button>}
  </div>;
}
