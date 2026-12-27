import { useState } from "react";

export function PinData({ pinned, sample, hasPin, onPin, onRemove }: {
  pinned: unknown;
  sample: unknown;
  hasPin: boolean;
  onPin: (value: unknown) => void;
  onRemove: () => void;
}) {
  const [text, setText] = useState(() => JSON.stringify(hasPin ? pinned : sample ?? {}, null, 2));
  const [error, setError] = useState("");
  return <details className="pin-data">
    <summary>{hasPin ? "Edit pinned test data" : "Pin test data"}</summary>
    <p>Saved pins replace this step’s output on manual draft runs. Review the sample before pinning it.</p>
    <form onSubmit={(event) => {
      event.preventDefault();
      try {
        const sample: unknown = JSON.parse(text);
        onPin(sample);
        setError("");
      } catch { setError("Enter valid JSON test data."); }
    }}>
      <label>Test output JSON<textarea value={text} onChange={(event) => setText(event.target.value)} rows={5} spellCheck={false} required /></label>
      {error && <p role="alert">{error}</p>}
      <div className="editor-actions">
        <button type="submit">{hasPin ? "Update pin" : "Pin output"}</button>
        {hasPin && <button type="button" className="secondary" onClick={onRemove}>Unpin output</button>}
      </div>
    </form>
  </details>;
}
