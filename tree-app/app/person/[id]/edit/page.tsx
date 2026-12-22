import type { Metadata } from "next";
import { notFound } from "next/navigation";
import ActionForm from "@/components/ActionForm";
import { ParentChoice } from "@/components/ParentFields";
import PersonLink from "@/components/PersonLink";
import { api, getPerson, isPlaceholder, yes } from "@/lib/api";
import { currentParents } from "@/lib/people";
import { deletePrivate, renamePrivate, updateParents, updatePrivate } from "../../actions";

export const metadata: Metadata = { title: "Edit person" };

type Params = Promise<{ id: string }>;

export default async function EditPerson({ params }: { params: Params }) {
  const p = await getPerson(decodeURIComponent((await params).id));
  if (!p) notFound();
  const parents = await currentParents(p.father, p.mother);
  if (!yes(p.private)) {
    // a parent set here can be taken off again, which brings back WikiTree's
    const mine = (await api<Record<string, string>[]>("/tree-overrides")).find((r) => r.wikitree_id === p.wikitree_id);
    const undo = (role: "father" | "mother") => (mine?.[role] ? "Use WikiTree's" : null);
    return (
      <>
        <h1>Edit <PersonLink p={p} /></h1>
        <p>This person&apos;s details come from WikiTree: change them there.
          {" "}<a href={`https://www.wikitree.com/wiki/${p.wikitree_id}`} target="_blank" rel="noreferrer">Open on WikiTree</a>.</p>
        <ActionForm action={updateParents}>
          <input type="hidden" name="id" value={p.wikitree_id} />
          <fieldset>
            <legend>Parents</legend>
            <ParentChoice role="father" current={parents.father} removeLabel={undo("father")} />
            <ParentChoice role="mother" current={parents.mother} removeLabel={undo("mother")} />
            <p className="help">Change these on WikiTree first, then use Refresh on their page, or enter the
              change here too: it is kept only until the WikiTree data here has it.</p>
          </fieldset>
        </ActionForm>
      </>
    );
  }

  return (
    <>
      <h1>Edit <PersonLink p={p} /></h1>
      <ActionForm action={updatePrivate}>
        <input type="hidden" name="id" value={p.wikitree_id} />
        <fieldset>
          <legend>Details</legend>
          <div className="edit-grid">
            <label>Given names<input name="given_names" defaultValue={p.given_names} /></label>
            <label>Surname at birth<input name="last_name_birth" defaultValue={p.last_name_birth} /></label>
            <label>Suffix<input name="suffix" defaultValue={p.suffix} /></label>
            <label>Sex
              <select name="sex" defaultValue={p.sex}>
                <option value="">unknown</option><option value="M">male</option><option value="F">female</option>
              </select>
            </label>
            <label>Birth year<input name="birth_year" defaultValue={p.birth_date} inputMode="numeric" pattern="[0-9]{3,4}" /></label>
            <label className="check"><input type="checkbox" name="is_living" defaultChecked={yes(p.is_living)} /> Living</label>
          </div>
          <label className="inline">Notes<textarea name="notes" rows={4} defaultValue={p.notes} /></label>
        </fieldset>
        <fieldset>
          <legend>Parents</legend>
          <ParentChoice role="father" current={parents.father} />
          <ParentChoice role="mother" current={parents.mother} />
        </fieldset>
      </ActionForm>

      <h2>{isPlaceholder(p.wikitree_id) ? "Give them their WikiTree ID" : "Change their ID"}</h2>
      <ActionForm action={renamePrivate} submit="Change ID">
        <input type="hidden" name="id" value={p.wikitree_id} />
        <p className="help">Kits and children follow the new ID.</p>
        <label className="inline">New WikiTree ID<input name="new_id" required pattern="^.+-[0-9]+$" /></label>
      </ActionForm>

      <h2>Delete</h2>
      <ActionForm action={deletePrivate} submit="Delete this person">
        <input type="hidden" name="id" value={p.wikitree_id} />
        <p className="help">Only possible once no children, kits or other records point at them. You can undo it.</p>
      </ActionForm>
    </>
  );
}
