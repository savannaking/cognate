import type { Metadata } from "next";
import Link from "next/link";
import ApiProblem from "@/components/ApiProblem";
import PersonLink from "@/components/PersonLink";
import { api, ApiError, getPeople, list } from "@/lib/api";
import ComparePlanForm from "@/components/ComparePlanForm";
import { allTags, kitName, kitRef, SEGMENT_SITES, siteLabel, SITES, splitTags, type Kit } from "@/lib/kits";

export const metadata: Metadata = { title: "DNA tests" };

type SP = Promise<Record<string, string | undefined>>;

export default async function DnaPage({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const tags = await allTags();
  let kits: Kit[] = [];
  let error: ApiError | null = null;
  try {
    kits = await api<Kit[]>("/kits/all", {
      query: { tag: sp.tag, surname: sp.surname, descendant_of: sp.descendant_of, site: sp.site, notes: sp.notes },
    });
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    error = e;
  }
  // which tag groups have a kit on each company whose downloads give segments; tags are on
  // people, so a kit is in a group through its person. Every kit, not the filtered list, so
  // the planner's menus don't follow the search below.
  const all = sp.tag || sp.surname || sp.descendant_of || sp.site || sp.notes
    ? await api<Kit[]>("/kits/all").catch(() => kits) : kits;
  const tagsBySite = Object.fromEntries(SEGMENT_SITES.map((s) => [s,
    tags.filter((t) => all.some((k) => k.site === s && k.managed !== "yes"
                                    && splitTags(k.tags).includes(t)))]));
  const people = await getPeople(kits.map((k) => k.wikitree_id).filter(Boolean));
  const unplaced = kits.filter((k) => !k.wikitree_id).length;

  return (
    <>
      <h1>DNA tests</h1>
      <div className="actions">
        <Link className="button" href="/dna/new">Add kit</Link>
        <Link className="button secondary" href="/dna/upload">Upload segment file</Link>
        <Link className="button secondary" href="/dna/paint">Chromosome painter</Link>
        <Link className="button secondary" href="/relationships">Relationships</Link>
      </div>

      <ComparePlanForm tagsBySite={tagsBySite} site={sp.site} tag={sp.tag} />

      <h2>Kits</h2>
      <form className="search-form" action="/dna">
        <label>Tag
          <select name="tag" defaultValue={sp.tag ?? ""}>
            <option value="">all</option>
            {tags.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label>Site
          <select name="site" defaultValue={sp.site ?? ""}>
            <option value="">all</option>
            {SITES.map((s) => <option key={s}>{s}</option>)}
            <option value="none">not recorded</option>
          </select>
        </label>
        <label>Surname<input name="surname" defaultValue={sp.surname ?? ""} /></label>
        <label>Notes contain<input name="notes" defaultValue={sp.notes ?? ""} placeholder="a GEDmatch name, say" /></label>
        <label>Descends from (WikiTree ID)<input name="descendant_of" defaultValue={sp.descendant_of ?? ""} /></label>
        <button type="submit">Filter</button>
      </form>
      {error && <ApiProblem error={error} />}
      <p className="muted small">{kits.length} kit{kits.length === 1 ? "" : "s"}{unplaced > 0 && `, ${unplaced} not placed in the tree`}.</p>
      <div className="table-wrap">
        <table className="results">
          <thead><tr><th>Kit</th><th>Name</th><th>Person</th><th>Site</th><th>Tags</th></tr></thead>
          <tbody>
            {kits.map((k) => (
              <tr key={k.kit_id}>
                <td><Link href={`/dna/kit/${kitRef(k)}`}>{kitRef(k)}</Link></td>
                <td>{kitName(k)}</td>
                <td>{k.wikitree_id ? <PersonLink p={people.get(k.wikitree_id)} id={k.wikitree_id} /> : <span className="muted small">not placed</span>}</td>
                <td>{k.site || <span className="muted small">{siteLabel(k.site)}</span>}</td>
                <td>{list(k.tags).map((t) => <Link key={t} className="tag" href={`/dna?tag=${encodeURIComponent(t)}`}>{t}</Link>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
