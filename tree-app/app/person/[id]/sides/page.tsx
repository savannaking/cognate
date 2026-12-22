import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ApiProblem from "@/components/ApiProblem";
import ChromosomeSides, { type SideRow } from "@/components/ChromosomeSides";
import { api, ApiError, getPeople, getPerson } from "@/lib/api";
import { displayName } from "@/lib/people";

export const metadata: Metadata = { title: "Chromosomes by side" };

type Params = Promise<{ id: string }>;

/** A row from sideConflicts: two matches whose comparisons cannot both be true. */
interface Conflict {
  chromosome: string; start_pos: string; end_pos: string; overlap_cm: string;
  match_a: string; name_a: string; match_b: string; name_b: string;
  says: string; against: string;
}

const MB = 1_000_000;
const mb = (s: string) => (Number(s) / MB).toFixed(1);

export default async function Sides({ params }: { params: Params }) {
  const { id } = await params;
  const who = decodeURIComponent(id);
  const person = await getPerson(who);
  if (!person) notFound();

  let rows: SideRow[] = [];
  let error: ApiError | null = null;
  try {
    rows = await api<SideRow[]>(`/people/${encodeURIComponent(who)}/sides`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    if (e.status !== 404) error = e;
  }

  // statements from the matches' own comparisons that cannot all be true (sideConflicts)
  let odd: Conflict[] = [];
  try {
    odd = await api<Conflict[]>(`/people/${encodeURIComponent(who)}/side-conflicts`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
  }

  const reference = rows.find((r) => r.reference)?.reference || "";
  const people = await getPeople([...rows.map((r) => r.side), reference]);

  const cm = rows.reduce((t, r) => t + Number(r.cm), 0);
  const clashes = rows.filter((r) => r.conflict).length;

  return (
    <>
      <h1>{displayName(person)}: chromosomes by side</h1>
      <p>
        <Link href={`/person/${encodeURIComponent(who)}/side-evidence`}>
          What put a segment on a copy
        </Link>
        {" · "}
        <Link href={`/person/${encodeURIComponent(who)}`}>Back to the profile</Link>
      </p>
      {error && <ApiProblem error={error} />}

      {rows.length === 0 ? (
        <p>
          None of this person&apos;s DNA has been put on a copy yet. That needs a tested child of
          theirs, and matches compared with both of them; run the reconstruction from their
          profile first.
        </p>
      ) : (
        <>
          <p>
            {cm.toFixed(0)} cM over {rows.length} stretch{rows.length === 1 ? "" : "es"}, each
            placed on one of the two copies and attributed to one parent:{" "}
            {[...new Set(rows.map((r) => r.side))].map((w, i, all) => (
              <span key={w}>
                <Link href={`/person/${encodeURIComponent(w)}`}>
                  {people.get(w) ? displayName(people.get(w)!) : w}
                </Link>
                {i < all.length - 1 ? ", " : ""}
              </span>
            ))}
            . Positions are build 37.
            {clashes > 0 && (
              <> {clashes} stretch{clashes === 1 ? "" : "es"} conflict with an overlapping one
              and are drawn in red: a match placed on the wrong side, or a segment whose edges
              are off.</>
            )}
          </p>
          <ChromosomeSides
            rows={rows}
            child={people.get(reference) ? displayName(people.get(reference)!) : reference} />
        </>
      )}

      {odd.length > 0 && (
        <>
          <h2>Comparisons that cannot all be true ({odd.length})</h2>
          <p className="help">
            Two matches over one stretch are on the same copy of a chromosome if they share it
            with each other and on opposite copies if they were compared and share nothing.
            Following these round asks one segment to be on both copies at once, so one of them
            is wrong: a segment that is identical by state rather than inherited, two readings
            merged into one row, a kit holding more than one person, or a match on the wrong
            side of the tree. Worth looking at rather than hiding.
          </p>
          <div className="table-wrap">
            <table className="results">
              <thead>
                <tr><th>Chr</th><th>Stretch (Mb)</th><th>cM</th><th>Between</th>
                  <th>Says</th><th>Already settled</th></tr>
              </thead>
              <tbody>
                {odd.map((c) => (
                  <tr key={`${c.chromosome}-${c.start_pos}-${c.match_a}-${c.match_b}`}>
                    <td>{c.chromosome}</td>
                    <td>{mb(c.start_pos)}–{mb(c.end_pos)}</td>
                    <td>{c.overlap_cm}</td>
                    <td>
                      <Link href={`/person/${encodeURIComponent(c.match_a)}`}>{c.name_a || c.match_a}</Link>
                      {" and "}
                      <Link href={`/person/${encodeURIComponent(c.match_b)}`}>{c.name_b || c.match_b}</Link>
                    </td>
                    <td>{c.says === "same" ? "same copy" : "opposite copies"}</td>
                    <td>{c.against === "same" ? "same copy" : "opposite copies"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
