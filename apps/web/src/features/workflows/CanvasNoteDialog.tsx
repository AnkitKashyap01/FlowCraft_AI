import { Dialog } from "../../app/ui";
import type { Graph } from "./types";

export type CanvasNote = NonNullable<Graph["notes"]>[string];

export function CanvasNoteDialog({ note, editable, onApply, onRemove, onClose }: {
  note: CanvasNote;
  editable: boolean;
  onApply: (note: CanvasNote) => void;
  onRemove?: () => void;
  onClose: () => void;
}) {
  return <Dialog title="Sticky note" onClose={onClose}>
    <form className="dialog-body stack" onSubmit={(event) => {
      event.preventDefault();
      if (!editable) return;
      const fields = new FormData(event.currentTarget);
      onApply({ ...note, text: String(fields.get("text") ?? ""), color: fields.get("color") as CanvasNote["color"] });
    }}>
      <label>Note text<textarea name="text" rows={6} maxLength={4000} defaultValue={note.text ?? ""}
        readOnly={!editable} required /></label>
      <label>Note color<select name="color" disabled={!editable} defaultValue={note.color ?? "amber"}>
        <option value="amber">Amber</option><option value="mint">Mint</option>
        <option value="blue">Blue</option><option value="rose">Rose</option>
      </select></label>
      {editable && <div className="editor-actions">
        <button type="submit">Save note</button>
        {onRemove && <button type="button" className="secondary" onClick={onRemove}>Remove note</button>}
      </div>}
    </form>
  </Dialog>;
}
