import type { Metadata } from "next";
import { redirect } from "next/navigation";
import ActionForm from "@/components/ActionForm";
import { api, getPerson, yes, type WikiTreeStatus } from "@/lib/api";
import { displayName } from "@/lib/people";
import { fetchFamily } from "../actions";

export const metadata: Metadata = { title: "Signed in to WikiTree" };

/** After signing in: which of the people here is them, then their family is fetched. */
export default async function You() {
  const { signed_in: me } = await api<WikiTreeStatus>("/wikitree");
  if (!me) redirect("/wikitree");
  const here = await getPerson(me);
  const living = here ? [] : (await api<Record<string, string>[]>("/tree-private"))
    .filter((p) => yes(p.placeholder) && yes(p.is_living));
  return (
    <>
      <h1>You&apos;re signed in to WikiTree</h1>
      <p>
        As {here ? displayName(here) : ""} <span className="muted">{me}</span>. Next, cognate gets you, your
        parents and everyone above them from WikiTree. Living people stay private, on this computer.
      </p>
      <ActionForm action={fetchFamily} submit="Get my family" busyLabel="Asking…">
        {living.length > 0 && (
          <fieldset>
            <legend>Are you already in this tree?</legend>
            <div className="edit-grid"><label>You are
              <select name="already" defaultValue="" required>
                <option value="" disabled>Choose…</option>
                <option value="no">not here yet</option>
                {living.map((p) => (
                  <option key={p.wikitree_id} value={p.wikitree_id}>
                    {displayName(p)}{p.birth_year ? `, b. ${p.birth_year}` : ""} ({p.wikitree_id})
                  </option>
                ))}
              </select>
            </label></div>
            <p className="help">
              You keep your DNA tests and everything entered for you, under your WikiTree ID. Parents
              and grandparents you entered are recognised by their surname at birth.
            </p>
          </fieldset>
        )}
      </ActionForm>
    </>
  );
}
