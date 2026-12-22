"use client";

import { startTransition, useActionState } from "react";

export interface FormState {
  error?: { title: string; message: string };
  ok?: string;
}

/** A form posting to a server action; shows the action's error (from dna-api) above it.
 *
 *  While the action runs the button says so and a spinner with `busy` beside it stands in for
 *  the result, so a step that takes a while (a reconstruction) does not look
 *  like nothing happened. Give `busy` for anything slower than a save. `extra` sits beside the
 *  button (links that belong with it). */
export default function ActionForm({ action, children, className, submit = "Save", busy, busyLabel, extra }: {
  action: (prev: FormState, form: FormData) => Promise<FormState>;
  children: React.ReactNode;
  className?: string;
  submit?: string | null;
  busy?: string;
  busyLabel?: string;
  extra?: React.ReactNode;
}) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    // Submitted by hand: React empties a form after its action, which would throw away what was
    // typed whenever dna-api refuses it. (`action` still serves until the page's scripts load.)
    <form action={formAction} className={className} onSubmit={(e) => {
      e.preventDefault();
      const data = new FormData(e.currentTarget, (e.nativeEvent as SubmitEvent).submitter);
      startTransition(() => formAction(data));
    }}>
      {state.error && !pending && (
        <div className="problem" role="alert"><strong>{state.error.title}</strong><div>{state.error.message}</div></div>
      )}
      {state.ok && !pending && <div className="ok" role="status">{state.ok}</div>}
      {pending && busy && (
        <div className="busy" role="status" aria-live="polite">
          <span className="spinner" aria-hidden="true" />
          <span>{busy}</span>
        </div>
      )}
      {children}
      {submit && (
        <div className="actions">
          <button type="submit" disabled={pending} aria-busy={pending || undefined}>
            {pending ? (busyLabel ?? (busy ? "Working…" : "Saving…")) : submit}
          </button>
          {extra}
        </div>
      )}
    </form>
  );
}
