import type { Metadata } from "next";
import ActionForm from "@/components/ActionForm";
import IdAndLiving from "@/components/IdAndLiving";
import ParentFields from "@/components/ParentFields";
import PersonLink from "@/components/PersonLink";
import PersonPicker from "@/components/PersonPicker";
import { getPerson } from "@/lib/api";
import { addParent, addPerson } from "../actions";

export const metadata: Metadata = { title: "Add person" };

type SP = Promise<Record<string, string | undefined>>;

function WhoGoesWhere() {
  return (
    <div className="note">
      <strong>Add living people here.</strong> They stay private, on this computer. People who have
      died belong on <a href="https://www.wikitree.com" target="_blank" rel="noreferrer">WikiTree</a>:
      add them there, then connect them here by entering their WikiTree ID as someone&apos;s parent.
    </div>
  );
}

export default async function NewPerson({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const role = sp.role === "father" || sp.role === "mother" ? sp.role : "";
  const child = sp.child && role ? await getPerson(sp.child) : null;

  if (child && role) {
    return (
      <>
        <h1>Add a {role}</h1>
        <p>For <PersonLink p={child} />.</p>
        <WhoGoesWhere />
        <ActionForm action={addParent} submit={`Add ${role}`}>
          <input type="hidden" name="child" value={child.wikitree_id} />
          <input type="hidden" name="role" value={role} />
          <fieldset><ParentFields role={role} required /></fieldset>
        </ActionForm>
      </>
    );
  }

  const self = sp.self === "1";
  return (
    <>
      <h1>{self ? "Add yourself" : "Add person"}</h1>
      {self && <p>Your tree starts with you. Add as much about your parents as you know now; the rest can come later.</p>}
      <WhoGoesWhere />
      <ActionForm action={addPerson} submit={self ? "Add me" : "Add person"}>
        <fieldset>
          <legend>{self ? "You" : "Who"}</legend>
          <div className="edit-grid">
            <label>Given names<input name="given_names" defaultValue={sp.given ?? ""} /></label>
            <label>Surname at birth<input name="last_name_birth" defaultValue={sp.surname ?? ""} /></label>
            <label>Suffix<input name="suffix" /></label>
            <label>Sex
              <select name="sex" defaultValue="">
                <option value="">unknown</option><option value="M">male</option><option value="F">female</option>
              </select>
            </label>
            <label>Birth year<input name="birth_year" inputMode="numeric" pattern="[0-9]{3,4}" /></label>
          </div>
          <div className="edit-grid">
            <IdAndLiving defaultId={sp.wikitree_id ?? ""} />
          </div>
        </fieldset>
        <fieldset>
          <legend>Parents</legend>
          {sp.father
            ? <PersonPicker name="father" label="Father" defaultValue={sp.father} />
            : <ParentFields role="father" />}
          {sp.mother
            ? <PersonPicker name="mother" label="Mother" defaultValue={sp.mother} />
            : <ParentFields role="mother" />}
        </fieldset>
        <fieldset>
          <legend>Notes</legend>
          <textarea name="notes" rows={3} aria-label="Notes" />
        </fieldset>
      </ActionForm>
    </>
  );
}
