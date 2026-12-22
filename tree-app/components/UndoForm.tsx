"use client";

import { undoChange } from "@/app/changes/actions";
import ActionForm from "@/components/ActionForm";
import type { Change } from "@/lib/api";

/** Undo a change, or put an undone one back. `at`: the page this is on, if it may need leaving. */
export default function UndoForm({ change, at }: { change: Change; at?: string }) {
  return (
    <ActionForm action={undoChange} className="undo-form" submit={null}>
      <input type="hidden" name="change_id" value={change.change_id} />
      {change.undone_at && <input type="hidden" name="redo" value="1" />}
      {at && <input type="hidden" name="at" value={at} />}
      <button type="submit" className="secondary">{change.undone_at ? "Redo" : "Undo"}</button>
    </ActionForm>
  );
}
