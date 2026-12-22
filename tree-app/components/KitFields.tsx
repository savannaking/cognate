import KitSiteFields from "./KitSiteFields";
import PersonPicker from "./PersonPicker";
import { type KitDetail } from "@/lib/kits";

/** The fields of a kit, for adding or editing one. A kit always belongs to a person, whose
 * name, sex and tags it shows; they are edited on the person. A kit is one test on one site,
 * and each site keeps its own fields; a test on two sites is two kits. */
export default function KitFields({ k, fixedSite = false }: { k?: Partial<KitDetail>; fixedSite?: boolean }) {
  return (
    <>
      <fieldset>
        <legend>Tester</legend>
        <div className="edit-grid">
          <PersonPicker name="wikitree_id" label="Person the kit belongs to" defaultValue={k?.wikitree_id ?? ""}
            help="Required. Someone not in the tree yet (a living tester, or anyone without a WikiTree ID): add them first with Add person." />
        </div>
      </fieldset>
      <fieldset>
        <legend>Kit</legend>
        <div className="edit-grid">
          <KitSiteFields k={k} fixed={fixedSite} />
        </div>
        <label className="inline">Notes<textarea name="notes" rows={3} defaultValue={k?.notes ?? ""}
          placeholder={'The name the tester is listed under there goes here, like: On GEDmatch as "Name".'} /></label>
      </fieldset>
    </>
  );
}
