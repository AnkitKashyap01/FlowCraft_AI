import { useEffect, useState } from "react";
import { api } from "../../app/api";
import type { Member, Session, Workspace } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage, fieldLabel } from "../workflows/types";
import { CredentialFields, oauthProvider, providers, readCredentials } from "./CredentialFields";
import type { Provider } from "./CredentialFields";
import { HttpDestinations } from "./HttpDestinations";
import "./connections.css";

export type ConnectionView = components["schemas"]["ConnectionView"];
type OAuthRedirect = components["schemas"]["OAuthRedirect"];

export function ConnectionsPanel({ session, workspace }: { session: Session; workspace: Workspace }) {
  const [provider, setProvider] = useState<Provider>("google");
  const [items, setItems] = useState<ConnectionView[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const query = new URLSearchParams(window.location.search);
  const workspacePath = "/workspaces/" + encodeURIComponent(workspace.id);
  const path = workspacePath + "/connections";
  const owner = workspace.role === "owner";

  useEffect(() => {
    let active = true;
    api<ConnectionView[]>(path).then((rows) => { if (active) setItems(rows); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    if (owner) {
      api<Member[]>(workspacePath + "/members").then((rows) => { if (active) setMembers(rows); })
        .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    }
    return () => { active = false; };
  }, [path, workspacePath, owner]);

  async function perform(callback: () => Promise<void>) {
    setBusy(true);
    setError("");
    setSuccess("");
    try { await callback(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function updateItems() {
    setItems(await api<ConnectionView[]>(path));
  }

  if (workspace.role === "viewer") return null;
  const status = query.get("workspace") === workspace.id ? query.get("connection") : null;

  return <details className="card connections-panel" open={status !== null || undefined}>
    <summary>Connections</summary>
    {(error || status === "error" || status === "denied") &&
      <p className="notice" role="alert">{error || "Account authorization could not be completed."}</p>}
    {(success || status === "ready") && <p className="workflow-notice" role="status">{success || "Account connected."}</p>}
    {!items.length && <p>No connections in this workspace.</p>}
    <ul className="connections-list">
      {items.map((item) => {
        const endpoint = path + "/" + encodeURIComponent(item.id);
        return <li key={item.id}>
          <div className="connection-summary">
            <strong>{item.label}</strong>
            <span>{fieldLabel(item.kind)}{item.account_label ? " · " + item.account_label : ""}</span>
            <span className="role">{fieldLabel(item.status)}</span>
          </div>
          {item.last_checked_at && <small>Last checked {new Date(item.last_checked_at).toLocaleString()}</small>}
          <div className="editor-actions">
            <button type="button" className="secondary" disabled={busy || item.status !== "ready"} onClick={() =>
              perform(async () => {
                await api(endpoint + "/test", { method: "POST", csrf: session.csrf_token });
                await updateItems();
                setSuccess("Account connection verified.");
              })}>Test connection</button>
            {owner && item.status === "ready" && <button type="button" className="secondary" disabled={busy} onClick={() =>
              perform(async () => {
                await api(endpoint + "/session", { method: "DELETE", csrf: session.csrf_token });
                await updateItems();
              })}>Disconnect</button>}
          </div>
          {owner && oauthProvider(item.kind) && <form className="connection-form" onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            void perform(async () => {
              const redirect = await api<OAuthRedirect>(endpoint + "/oauth/start", {
                method: "POST", csrf: session.csrf_token, body: { read_only: data.get("read_only") === "on" },
              });
              window.location.assign(redirect.authorization_url);
            });
          }}>
            <label className="inline-check"><input name="read_only" type="checkbox" /> Request read access</label>
            <button disabled={busy}>{item.status === "ready" ? "Reauthorize" : "Authorize account"}</button>
          </form>}
          {owner && !oauthProvider(item.kind) && <details>
            <summary>Replace credentials</summary>
            <form className="connection-form" onSubmit={(event) => {
              event.preventDefault();
              const form = event.currentTarget;
              const data = new FormData(form);
              void perform(async () => {
                await api(endpoint + "/credentials", { method: "PUT", csrf: session.csrf_token, body: { credentials: readCredentials(data) } });
                await updateItems();
                form.reset();
              });
            }}><CredentialFields provider={item.kind as Provider} /><button disabled={busy}>Update credentials</button></form>
          </details>}
          {owner && members.some((member) => member.role === "editor") && <form className="connection-form"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              void perform(async () => {
                await api(endpoint + "/grants/" + encodeURIComponent(String(data.get("member"))), {
                  method: "PUT", csrf: session.csrf_token, body: { enabled: data.get("grant") === "share" },
                });
                setSuccess("Connection access updated.");
              });
            }}>
            <label>Editor<select name="member">{members.filter((member) => member.role === "editor").map((member) =>
              <option key={member.user_id} value={member.user_id}>{member.name}</option>)}</select></label>
            <label>Access<select name="grant"><option value="share">Share</option><option value="revoke">Revoke</option></select></label>
            <button className="secondary" disabled={busy}>Update access</button>
          </form>}
        </li>;
      })}
    </ul>
    {owner && <form className="connection-form" onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      void perform(async () => {
        await api(path, {
          method: "POST", csrf: session.csrf_token, body: { label: data.get("label"), provider, credentials: readCredentials(data) },
        });
        await updateItems();
        form.reset();
      });
    }}>
      <label>Connection label<input name="label" required maxLength={120} /></label>
      <label>Provider<select name="provider" value={provider} onChange={(event) => setProvider(event.target.value as Provider)}>
        {Object.entries(providers).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <CredentialFields key={provider} provider={provider} />
      <button disabled={busy}>Add connection</button>
    </form>}
    {owner && <HttpDestinations workspacePath={workspacePath} session={session} />}
  </details>;
}
