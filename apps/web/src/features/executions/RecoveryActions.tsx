import type { components } from "../../generated/api";

type Detail = components["schemas"]["RunDetail"];

export function RecoveryActions({ detail, busy, onRetry, onDebug }: {
  detail: Detail;
  busy: boolean;
  onRetry: (revision: "original" | "current") => void;
  onDebug: () => void;
}) {
  return <div className="recovery-actions">
    {detail.replay_available && <button type="button" className="secondary" disabled={busy} onClick={onDebug}>
      {detail.status === "succeeded" ? "Copy data to editor" : "Debug in editor"}
    </button>}
    {detail.retry_available && <details>
      <summary>Retry execution</summary>
      <p>Reuse completed step results and continue with the saved input.</p>
      <button type="button" className="secondary" disabled={busy} onClick={() => onRetry("original")}>Retry original revision</button>
      <button type="button" className="secondary" disabled={busy} onClick={() => onRetry("current")}>Retry current saved revision</button>
    </details>}
  </div>;
}
