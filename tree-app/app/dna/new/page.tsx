import type { Metadata } from "next";
import ActionForm from "@/components/ActionForm";
import KitFields from "@/components/KitFields";
import { addKit } from "../actions";

export const metadata: Metadata = { title: "Add kit" };

type SP = Promise<{ wikitree_id?: string }>;

/** A kit is added to a person, so this is usually reached from their page (?wikitree_id=). */
export default async function NewKit({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  return (
    <>
      <h1>Add kit</h1>
      <p className="help">
        A kit belongs to a person: pick who took the test (add them first if they aren&apos;t in
        the tree). Leave anything unknown blank.
      </p>
      <ActionForm action={addKit} submit="Add kit">
        <KitFields k={{ wikitree_id: sp.wikitree_id ?? "" }} />
      </ActionForm>
    </>
  );
}
