import { useEffect, useState } from "react";
import { api } from "../../app/api";
import type { components } from "../../generated/api";
import { errorMessage } from "../workflows/types";

type Reviewer = components["schemas"]["Reviewer"];

export function ReviewerPicker({ workspacePath, value, editable, onChange }: {
  workspacePath: string;
  value: unknown;
  editable: boolean;
  onChange: (reviewers: string[]) => void;
}) {
  const [reviewers, setReviewers] = useState<Reviewer[]>([]);
  const [error, setError] = useState("");
  const selected = Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
  useEffect(() => {
    if (!editable) return;
    let active = true;
    api<Reviewer[]>(workspacePath + "/reviewers").then((items) => { if (active) setReviewers(items); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [workspacePath, editable]);
  const choices = [
    ...reviewers,
    ...selected.filter((id) => !reviewers.some((item) => item.id === id)).map((id) => ({ id, name: id })),
  ];
  return <fieldset className="reviewer-picker">
    <legend>Reviewers</legend>
    {error && <p role="alert" className="notice">{error}</p>}
    {!choices.length && <p>No reviewers selected.</p>}
    {choices.map((person) => <label key={person.id}>
      <input type="checkbox" disabled={!editable} checked={selected.includes(person.id)} onChange={(event) =>
        onChange(event.target.checked ? [...selected, person.id] : selected.filter((id) => id !== person.id))} />
      {person.name}
    </label>)}
  </fieldset>;
}
