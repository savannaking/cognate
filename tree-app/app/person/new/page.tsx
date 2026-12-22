import type { Metadata } from "next";
import ActionForm from "@/components/ActionForm";
import IdAndLiving from "@/components/IdAndLiving";
import PersonLink from "@/components/PersonLink";
import PersonPicker from "@/components/PersonPicker";
import { getPerson, yes } from "@/lib/api";
import { addPerson } from "../actions";

export const metadata: Metadata = { title: "Add person" };

type SP = Promise<Record<string, string | undefined>>;

export default async function NewPerson({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const role = sp.role === "father" || sp.role === "mother" ? sp.role : "";
  const child = sp.child && role ? await getPerson(sp.child) : null;

  return (
    <>
      <h1>Add person</h1>
      {child && (
        <p>As the {role} of <PersonLink p={child} />.</p>
      )}
      <ActionForm action={addPerson} submit="Add person">
        {child && <><input type="hidden" name="child" value={child.wikitree_id} /><input type="hidden" name="role" value={role} /></>}
        <fieldset>
          <legend>Who</legend>
          <div className="edit-grid">
            <IdAndLiving defaultId={sp.wikitree_id ?? ""} defaultLiving={child ? yes(child.is_living) : undefined} />
          </div>
          <div className="edit-grid">
            <label>Given names<input name="given_names" defaultValue={sp.given ?? ""} /></label>
            <label>Surname at birth<input name="last_name_birth" defaultValue={sp.surname ?? (role === "father" ? child?.last_name_birth : "") ?? ""} /></label>
            <label>Suffix<input name="suffix" /></label>
            <label>Sex
              <select name="sex" defaultValue={role === "father" ? "M" : role === "mother" ? "F" : ""}>
                <option value="">unknown</option><option value="M">male</option><option value="F">female</option>
              </select>
            </label>
            <label>Birth year<input name="birth_year" inputMode="numeric" pattern="[0-9]{3,4}" /></label>
          </div>
        </fieldset>
        <fieldset>
          <legend>Parents</legend>
          <div className="edit-grid">
            <PersonPicker name="father" label="Father" defaultValue={sp.father ?? ""} />
            <PersonPicker name="mother" label="Mother" defaultValue={sp.mother ?? ""} />
          </div>
        </fieldset>
        <fieldset>
          <legend>Notes</legend>
          <textarea name="notes" rows={3} />
        </fieldset>
      </ActionForm>
    </>
  );
}
