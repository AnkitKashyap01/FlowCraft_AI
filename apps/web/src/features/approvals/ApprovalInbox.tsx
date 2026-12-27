import { useEffect, useState } from "react";
import { api } from "../../app/api";
import type { Session, Workspace } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";
import "./approvals.css";

type Review = components["schemas"]["ApprovalView"];

export function ApprovalInbox({ session, workspace, expanded }: { session: Session; workspace: Workspace; expanded?: boolean }) {
  const [pending, setPending] = useState<Review[]>([]);
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const path = "/workspaces/" + encodeURIComponent(workspace.id) + "/approvals";

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const approvals = await api<Review[]>(path);
        if (active) setPending(approvals);
      } catch (failure) {
        if (active) setError(errorMessage(failure));
      } finally {
        if (active) timer = window.setTimeout(poll, 2_000);
      }
    }
    void poll();
    return () => { active = false; window.clearTimeout(timer); };
  }, [path]);

  async function decide(id: string, status: "approved" | "rejected", note: string) {
    setBusy(id);
    setError("");
    setMessage("");
    try {
      await api(path + "/" + encodeURIComponent(id) + "/decision", {
        method: "POST", csrf: session.csrf_token, body: { status, note },
      });
      setPending((items) => items.filter((item) => item.id !== id));
      setMessage(status === "approved" ? "Review approved." : "Review rejected.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(undefined);
    }
  }

  return <details className="card approval-inbox" open={expanded || undefined}>
    <summary>Approvals {pending.length > 0 && <span aria-label={`${pending.length} pending`}>({pending.length})</span>}</summary>
    {error && <p role="alert" className="notice">{error}</p>}
    {message && <p role="status" className="workflow-notice">{message}</p>}
    {!pending.length && <p>No pending reviews assigned to you.</p>}
    {pending.map((item) => <article key={item.id} className="approval-request">
      <h3>{item.title}</h3>
      <p>Expires {new Date(item.expires_at).toLocaleString()}</p>
      <pre>{JSON.stringify(item.review, null, 2)}</pre>
      <form onSubmit={(event) => {
        event.preventDefault();
        const submitted = (event.nativeEvent as SubmitEvent).submitter;
        if (!(submitted instanceof HTMLButtonElement)) return;
        const note = new FormData(event.currentTarget).get("note");
        void decide(item.id, submitted.value === "approved" ? "approved" : "rejected", String(note ?? ""));
      }}>
        <label>Decision note<input name="note" maxLength={2000} /></label>
        <div className="editor-actions">
          <button value="approved" disabled={busy === item.id}>Approve</button>
          <button className="secondary" value="rejected" disabled={busy === item.id}>Reject</button>
        </div>
      </form>
    </article>)}
  </details>;
}
