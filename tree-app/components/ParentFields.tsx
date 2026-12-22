"use client";

import { useState } from "react";
import PersonPicker from "./PersonPicker";

export type ParentRole = "father" | "mother";

export interface CurrentParent { id: string; name: string }

/** A parent on a form that may already have one: who they are now, with the way to someone else
 *  or to no one. Until then the parent they have is sent on as it is, in <role>. */
export function ParentChoice({ role, current, removeLabel = "Remove" }: {
  role: ParentRole; current: CurrentParent | null; removeLabel?: string | null;
}) {
  const [mode, setMode] = useState<"keep" | "change" | "remove">("keep");
  if (!current) return <ParentFields role={role} />;
  const label = role === "father" ? "Father" : "Mother";
  const keep = <button type="button" className="link" onClick={() => setMode("keep")}>Keep {current.name}</button>;

  if (mode === "change") {
    return <div className="parent-choice"><ParentFields role={role} required /><p className="help">{keep}</p></div>;
  }
  return (
    <div className="parent-choice" role="group" aria-label={label}>
      <h3>{label}</h3>
      <input type="hidden" name={role} value={mode === "keep" ? current.id : ""} />
      {mode === "keep" ? (
        <p>
          {current.name} <span className="muted small">{current.id}</span>
          <span className="parent-buttons">
            <button type="button" className="secondary small-button" onClick={() => setMode("change")}>Change</button>
            {removeLabel && (
              <button type="button" className="secondary small-button" onClick={() => setMode("remove")}>{removeLabel}</button>
            )}
          </span>
        </p>
      ) : (
        <p className="help">{current.name} will no longer be the {role} once you save. They stay in the tree. {keep}</p>
      )}
    </div>
  );
}

/** One parent: first whether they are living. A living parent becomes a new private person (or
 *  is one already here); one who has died is given by their WikiTree ID. The fields are named
 *  <role>_status, <role>_given_names and so on; readParent in app/person/actions.ts reads them. */
export default function ParentFields({ role, required = false }: { role: ParentRole; required?: boolean }) {
  const [status, setStatus] = useState("");
  const [here, setHere] = useState(false);
  const label = role === "father" ? "Father" : "Mother";

  const option = (value: string, text: string) => (
    <label className="check">
      <input type="radio" name={`${role}_status`} value={value} checked={status === value} required={required}
        onChange={() => setStatus(value)} />
      {text}
    </label>
  );

  return (
    <div className="parent-fields" role="group" aria-label={label}>
      <h3>{label}</h3>
      <div className="parent-status">
        {option("living", "Living")}
        {option("died", "Has died")}
        {!required && option("", "Add later")}
      </div>

      {status === "living" && !here && (
        <>
          <div className="edit-grid">
            <label>Given names<input name={`${role}_given_names`} required /></label>
            <label>Surname at birth<input name={`${role}_last_name_birth`} required /></label>
            <label>Birth year<input name={`${role}_birth_year`} inputMode="numeric" pattern="[0-9]{3,4}" /></label>
            <label>WikiTree ID, if they have one<input name={`${role}_wikitree_id`} placeholder="e.g. Sample-412" /></label>
          </div>
          <p className="help">
            They are added as a private person, only on this computer, also when they have a WikiTree ID.{" "}
            <button type="button" className="link" onClick={() => setHere(true)}>Already in this tree?</button>
          </p>
        </>
      )}
      {status === "living" && here && (
        <>
          <PersonPicker name={`${role}_id`} label={`${label}'s ID in this tree`} required />
          <p className="help">
            <button type="button" className="link" onClick={() => setHere(false)}>Add someone new instead</button>
          </p>
        </>
      )}
      {status === "died" && (
        <>
          <PersonPicker name={`${role}_id`} label={`${label}'s WikiTree ID`} required />
          <p className="help">
            Like Sample-412, or the address of their WikiTree page. Not on WikiTree yet?{" "}
            <a href="https://www.wikitree.com/wiki/Help:Creating_a_New_Person" target="_blank" rel="noreferrer">Add them there</a> first.
          </p>
        </>
      )}
    </div>
  );
}
