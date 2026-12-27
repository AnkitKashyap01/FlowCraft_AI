import { useState } from "react";
import { api } from "../../app/api";
import type { Session } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";
import type { Workflow } from "../workflows/types";
import "./builder.css";

type Proposal = components["schemas"]["RevisionProposal"];

export function RevisionPanel({ path, workflow, session, dirty, onApplied }: {
  path: string;
  workflow: Workflow;
  session: Session;
  dirty: boolean;
  onApplied: (workflow: Workflow) => void;
}) {
  const [proposal, setProposal] = useState<Proposal>();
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
  return <details className="prompt-builder">
    <summary>Revise with a prompt</summary>
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void act(async () => {
        const result = await api<Proposal>(path + "/ai/revise", {
          method: "POST", csrf: session.csrf_token,
          body: { prompt: form.get("instruction"), expected_revision: workflow.revision },
        });
        setProposal(result);
      });
    }}>
      <label>Describe the change<textarea name="instruction" rows={2} maxLength={4000} required /></label>
      <button disabled={busy || dirty}>Preview revision</button>
    </form>
    {error && <p className="notice" role="alert">{error}</p>}
    {message && <p className="workflow-notice" role="status">{message}</p>}
    {available && <div className="revision-preview">
      <h4>Proposed changes</h4>
      {available.clarification && <p>{available.clarification}</p>}
      {!available.changed_node_ids.length && <p>No node changes proposed.</p>}
      {available.changed_node_ids.length > 0 && <ul>{available.changed_node_ids.map((id) => {
        const item = available.graph.nodes?.find((node) => node.id === id);
        return <li key={id}><strong>{id}</strong>
          {item ? <pre>{JSON.stringify({ type: item.type, operation: item.operation, connection_id: item.connection_id, config: item.config }, null, 2)}</pre> : <p>Remove this node.</p>}
        </li>;
      })}</ul>}
      {!available.validation.ready && <ul>
        {available.validation.requirements.map((item, index) => <li key={index}>{item.message}</li>)}
      </ul>}
      <div className="editor-actions">
        <button disabled={busy || dirty} onClick={() => act(async () => {
          const updated = await api<Workflow>(path, {
            method: "PATCH", csrf: session.csrf_token,
            body: { expected_revision: available.expected_revision, graph: available.graph },
          });
          onApplied(updated);
          setProposal(undefined);
          setMessage("Revision applied to the draft.");
        })}>Apply revision</button>
        <button className="secondary" disabled={busy} onClick={() => setProposal(undefined)}>Dismiss proposal</button>
      </div>
    </div>}
  </details>;
}
