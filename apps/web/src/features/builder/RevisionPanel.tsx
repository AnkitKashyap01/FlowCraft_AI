import { useState } from "react";
import { api } from "../../app/api";
import type { Session } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";
import type { Workflow } from "../workflows/types";
import "./builder.css";

export type Proposal = components["schemas"]["RevisionProposal"];

export function RevisionPanel({ path, workflow, session, dirty, open, proposal, onProposal, onClose, onApplied }: {
  path: string;
  workflow: Workflow;
  session: Session;
  dirty: boolean;
  open: boolean;
  proposal?: Proposal;
  onProposal: (proposal?: Proposal) => void;
  onClose: () => void;
  onApplied: (workflow: Workflow, nodeId?: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setMessage("");
    try { await action(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  const available = proposal?.expected_revision === workflow.revision ? proposal : undefined;
  const isNew = !workflow.graph.nodes?.length;
  function apply(nodeId?: string) {
    if (!available || dirty || busy) return;
    return act(async () => {
      const updated = await api<Workflow>(path, {
        method: "PATCH", csrf: session.csrf_token,
        body: {
          expected_revision: available.expected_revision,
          graph: available.graph,
          name: workflow.name === "Untitled workflow" ? available.name ?? undefined : undefined,
        },
      });
      onApplied(updated, nodeId);
      onProposal(undefined);
      setMessage(isNew ? "Draft generated." : "Revision applied to the draft.");
    });
  }
  return <aside className="prompt-builder builder-drawer" hidden={!open} aria-label="AI workflow builder">
    <div className="inspector-heading"><h2>AI workflow builder</h2>
      <button type="button" className="text-button" onClick={onClose}>Close builder</button>
    </div>
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void act(async () => {
        const result = await api<Proposal>(path + "/ai/revise", {
          method: "POST", csrf: session.csrf_token,
          body: { prompt: form.get("instruction"), expected_revision: workflow.revision },
        });
        onProposal(result);
      });
    }}>
      <label>{isNew ? "Describe the workflow" : "Describe the change"}<textarea name="instruction" rows={3} maxLength={4000} required /></label>
      <button disabled={busy || dirty}>{busy ? "Preparing preview…" : isNew ? "Preview draft" : "Preview revision"}</button>
      {dirty && <small>Save the draft before requesting a proposal.</small>}
    </form>
    {error && <p className="notice" role="alert">{error}</p>}
    {message && <p className="workflow-notice" role="status">{message}</p>}
    {available && <div className="revision-preview">
      <h4>Proposed changes</h4>
      {available.clarification && <p>{available.clarification}</p>}
      <div className="editor-actions">
        <button disabled={busy || dirty} onClick={() => apply()}>{isNew ? "Apply draft" : "Apply revision"}</button>
        <button className="secondary" disabled={busy} onClick={() => onProposal(undefined)}>Dismiss proposal</button>
      </div>
      {!available.validation.ready && <ul>
        {available.validation.requirements.map((item, index) => <li key={index}>
          {item.message}
          {item.node_id && <button type="button" className="text-button" disabled={busy || dirty}
            onClick={() => apply(item.node_id!)}>Apply and open {item.node_id} setup</button>}
        </li>)}
      </ul>}
      {!available.changed_node_ids.length && <p>No node changes proposed.</p>}
      {available.changed_node_ids.length > 0 && <ul>{available.changed_node_ids.map((id) => {
        const item = available.graph.nodes?.find((node) => node.id === id);
        return <li key={id}><strong>{item?.display_name ?? id}</strong>
          {item ? <pre>{JSON.stringify({ type: item.type, operation: item.operation, connection_id: item.connection_id, config: item.config }, null, 2)}</pre> : <p>Remove this node.</p>}
        </li>;
      })}</ul>}
    </div>}
  </aside>;
}
