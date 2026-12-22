import type { Metadata } from "next";
import { notFound } from "next/navigation";
import ActionForm from "@/components/ActionForm";
import PersonLink from "@/components/PersonLink";
import PersonPicker from "@/components/PersonPicker";
import { getPerson, yes } from "@/lib/api";
import { setParents } from "../../actions";

export const metadata: Metadata = { title: "Edit parents" };

type Params = Promise<{ id: string }>;

export default async function EditParents({ params }: { params: Params }) {
  const p = await getPerson(decodeURIComponent((await params).id));
  if (!p) notFound();
  const priv = yes(p.private);

  return (
    <>
      <h1>Parents of <PersonLink p={p} /></h1>
      <p className="help">
        {priv
          ? "Leave a parent blank to remove them."
          : "Make the change on WikiTree first. Then use Refresh on their page, or enter it here: it is kept only until the WikiTree data here has it. A blank parent means the one WikiTree has."}
      </p>
      <ActionForm action={setParents}>
        <input type="hidden" name="id" value={p.wikitree_id} />
        <div className="edit-grid">
          <PersonPicker name="father" label="Father" defaultValue={p.father} />
          <PersonPicker name="mother" label="Mother" defaultValue={p.mother} />
        </div>
      </ActionForm>
    </>
  );
}
