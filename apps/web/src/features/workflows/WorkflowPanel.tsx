import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../../app/api";
import type { Session, Workspace } from "../../app/api";
import { Editor } from "./Editor";
import { PromptBuilder } from "../builder/PromptBuilder";
import { errorMessage } from "./types";
import type { Operation, Workflow, WorkflowSummary } from "./types";
import "./workflows.css";

export function WorkflowPanel({ session, workspace }: { session: Session; workspace: Workspace }) {
  const [items, setItems] = useState<WorkflowSummary[]>([]);
  const [operations, setOperations] = useState<Operation[]>([]);
  const [opened, setOpened] = useState<Workflow>();
  const [clarification, setClarification] = useState<string | null>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const base = "/workspaces/" + encodeURIComponent(workspace.id) + "/workflows";

  useEffect(() => {
    let active = true;
    Promise.all([api<WorkflowSummary[]>(base), api<Operation[]>("/catalog/operations")])
      .then(([workflows, manifests]) => {
        if (active) {
          setItems(workflows);
          setOperations(manifests);
        }
      })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [base]);

  function saveItem(workflow: Workflow) {
    setItems((current) => [workflow, ...current.filter((item) => item.id !== workflow.id)]);
  }

  async function open(id: string) {
    setBusy(true);
    setError("");
    try {
      setClarification(null);
      setOpened(await api<Workflow>(base + "/" + encodeURIComponent(id)));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const workflow = await api<Workflow>(base, {
        method: "POST",
        body: { name: form.get("workflow_name") },
        csrf: session.csrf_token,
      });
      setClarification(null);
      saveItem(workflow);
      setOpened(workflow);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (opened) return <Editor key={opened.id}
    workflow={opened} clarification={clarification} base={base} session={session} role={workspace.role}
    operations={operations} onUpdate={saveItem} onClose={() => setOpened(undefined)}
    onDuplicate={(workflow) => { setClarification(null); saveItem(workflow); setOpened(workflow); }} />;

  return <section className="card workflow-section">
    <h2>Workflows</h2>
    {workspace.role !== "viewer" && <PromptBuilder workspacePath={base.replace(/\/workflows$/, "")} session={session}
      onGenerated={(result) => {
        setClarification(result.clarification);
        saveItem(result.workflow);
        setOpened(result.workflow);
      }} />}
    {error && <p className="notice" role="alert">{error}</p>}
    {busy && <p role="status">Loading workflows…</p>}
    {workspace.role !== "viewer" && <form className="workflow-create" onSubmit={create}>
      <label>Workflow name<input name="workflow_name" required maxLength={120} /></label>
      <button disabled={busy || !operations.length}>Create workflow</button>
    </form>}
    {!busy && !error && !items.length && <p>No workflows in this workspace.</p>}
    <ul className="workflow-list">
      {items.map((item) => <li key={item.id}>
        <button className="text-button" disabled={busy} onClick={() => open(item.id)}>{item.name}</button>
        <span>{item.archived ? "Archived" : `Draft revision ${item.revision}`}</span>
      </li>)}
    </ul>
  </section>;
}
