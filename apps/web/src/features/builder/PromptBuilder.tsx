import { useState } from "react";
import { api } from "../../app/api";
import type { Session } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";
import "./builder.css";

type Generated = components["schemas"]["Generated"];

export function PromptBuilder({ workspacePath, session, onGenerated }: {
  workspacePath: string;
  session: Session;
  onGenerated: (result: Generated) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return <details className="prompt-builder">
    <summary>Generate from a prompt</summary>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      setBusy(true);
      setError("");
      try {
        const result = await api<Generated>(workspacePath + "/ai/generate", {
          method: "POST", csrf: session.csrf_token, body: { prompt: form.get("prompt") },
        });
        onGenerated(result);
      } catch (failure) {
        setError(errorMessage(failure));
      } finally {
        setBusy(false);
      }
    }}>
      <label>Describe the workflow<textarea name="prompt" rows={3} maxLength={4000} required /></label>
      {error && <p className="notice" role="alert">{error}</p>}
      <button disabled={busy}>{busy ? "Generating…" : "Generate draft"}</button>
    </form>
  </details>;
}
