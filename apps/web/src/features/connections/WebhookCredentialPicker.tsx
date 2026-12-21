import { useEffect, useState } from "react";
import type { Session } from "../../app/api";
import { api } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";

type Credential = components["schemas"]["SigningCredentialView"];

export function WebhookCredentialPicker({ workspacePath, session, value, editable, owner, onChange }: {
  workspacePath: string;
  session: Session;
  value: string;
  editable: boolean;
  owner: boolean;
  onChange: (id: string) => void;
}) {
  const [items, setItems] = useState<Credential[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const endpoint = workspacePath + "/webhook-credentials";
  useEffect(() => {
    if (!editable) return;
    let active = true;
    api<Credential[]>(endpoint).then((credentials) => { if (active) setItems(credentials); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [editable, endpoint]);
  return <>
    <label>Signing credential
      <select disabled={!editable || busy} value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">Select a signing credential</option>
        {value && !items.some((item) => item.id === value) && <option value={value}>{value}</option>}
        {items.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}
      </select>
    </label>
    {error && <p role="alert" className="notice">{error}</p>}
    {owner && editable && <details>
      <summary>Add a signing credential</summary>
      <form className="stack" onSubmit={async (event) => {
        event.preventDefault();
        setError("");
        setBusy(true);
        const form = event.currentTarget;
        const data = new FormData(form);
        try {
          const created = await api<Credential>(endpoint, {
            method: "POST", csrf: session.csrf_token,
            body: { label: data.get("label"), secret: data.get("secret") },
          });
          setItems((current) => [...current, created]);
          onChange(created.id);
          form.reset();
        } catch (failure) {
          setError(errorMessage(failure));
        } finally {
          setBusy(false);
        }
      }}>
        <label>Credential label<input name="label" maxLength={120} required /></label>
        <label>Signing secret<input name="secret" type="password" minLength={32} maxLength={512}
          autoComplete="new-password" required /></label>
        <button disabled={busy}>Save signing credential</button>
      </form>
    </details>}
  </>;
}
