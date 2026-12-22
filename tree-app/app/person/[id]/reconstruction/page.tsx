import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ApiProblem from "@/components/ApiProblem";
import ReconstructedGenome, { type AssignedRow } from "@/components/ReconstructedGenome";
import { api, ApiError, getPeople, getPerson } from "@/lib/api";
import { hasMatches, kitRef, personKits, siteLabel } from "@/lib/kits";
import { displayName } from "@/lib/people";

export const metadata: Metadata = { title: "Reconstructed DNA" };

type Params = Promise<{ id: string }>;

const GENOME_CM = 6800;        // autosomal total on GEDmatch's map, for the share covered

export default async function Reconstruction({ params }: { params: Params }) {
  const { id } = await params;
  const who = decodeURIComponent(id);
  const person = await getPerson(who);
  if (!person) notFound();
  // Someone with a kit is not reconstructed: their own DNA says what this could only infer.
  // The rows are kept all the same, since they are what puts a descendant's stretch on a side.
  const kits = (await personKits(who).catch(() => [])).filter(hasMatches);

  let rows: AssignedRow[] = [];
  let error: ApiError | null = null;
  try {
    rows = await api<AssignedRow[]>(`/people/${encodeURIComponent(who)}/reconstruction`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    if (e.status !== 404) error = e;
  }

  const sources = [...new Set(rows.map((r) => r.match_person).filter(Boolean))];
  const people = await getPeople(sources);
  const names = Object.fromEntries([...people].map(([w, p]) => [w, displayName(p)]));

  // overlapping readings of one stretch are one piece of this person, so count it once
  let cm = 0;
  for (const chr of new Set(rows.map((r) => r.chromosome))) {
    const here = rows.filter((r) => r.chromosome === chr)
      .map((r) => [Number(r.start_pos), Number(r.end_pos), Number(r.cm)] as const)
      .sort((a, b) => a[0] - b[0]);
    let end = -1;
    let best = 0;
    for (const [s, e, c] of here) {
      if (s <= end) { best = Math.max(best, c); end = Math.max(end, e); }
      else { cm += best; best = c; end = e; }
    }
    cm += best;
  }
  const confirmed = rows.filter((r) => r.confidence === "confirmed").length;

  return (
    <>
      <h1>{displayName(person)}: {kits.length > 0 ? "DNA that came through them" : "reconstructed DNA"}</h1>
      <p>
        <Link href={`/person/${encodeURIComponent(who)}`}>Back to the profile</Link>
      </p>
      {kits.length > 0 && (
        <p>
          They tested, so nothing here is a reconstruction of them: their own DNA is in{" "}
          {kits.map((k) => (
            <Link key={kitRef(k)} href={`/dna/kit/${kitRef(k)}`} className="tag">
              {kitRef(k)} <span className="muted">{siteLabel(k.site)}</span>
            </Link>
          ))}{". "}
          What is below is which stretches of a descendant&apos;s DNA came down through them,
          which is what the chromosomes-by-side pages are built on.
        </p>
      )}
      {error && <ApiProblem error={error} />}

      {rows.length === 0 ? (
        <p>
          Nothing has been assigned to this person yet. Run a reconstruction from the profile of
          a tester who descends from them.
        </p>
      ) : (
        <>
          <p>
            {cm.toFixed(0)} cM in {rows.length} assigned segment{rows.length === 1 ? "" : "s"},
            about {((100 * cm) / GENOME_CM).toFixed(1)}% of an autosomal genome.{" "}
            {confirmed} confirmed, {rows.length - confirmed} provisional. Positions are build 37.
          </p>
          <ReconstructedGenome rows={rows} names={names} />
        </>
      )}
    </>
  );
}
