import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ApiProblem from "@/components/ApiProblem";
import { api, ApiError, getPeople, getPerson } from "@/lib/api";
import { displayName } from "@/lib/people";

export const metadata: Metadata = { title: "What put a segment on a copy" };

type Params = Promise<{ id: string }>;
type SP = Promise<Record<string, string | string[] | undefined>>;

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
const MB = 1_000_000;
const mb = (s: string) => (Number(s) / MB).toFixed(1);

/** A row from sideEvidence: one comparison between two of this tester's matches. */
interface Row {
  chromosome: string; start_pos: string; end_pos: string; overlap_cm: string;
  match_a: string; name_a: string; a_cm: string; cluster_a: string;
  match_b: string; name_b: string; b_cm: string; cluster_b: string;
  says: string; applied: string;
}

export default async function SideEvidence(
  { params, searchParams }: { params: Params; searchParams: SP },
) {
  const { id } = await params;
  const sp = await searchParams;
  const who = decodeURIComponent(id);
  const person = await getPerson(who);
  if (!person) notFound();

  const match = one(sp.match).trim();
  const chr = one(sp.chr).trim();
  const q = new URLSearchParams();
  if (match) q.set("match", match);
  if (chr) q.set("chromosomes", chr);

  let rows: Row[] = [];
  let error: ApiError | null = null;
  try {
    rows = await api<Row[]>(`/people/${encodeURIComponent(who)}/side-evidence?${q}`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    error = e;
  }
  const names = await getPeople(rows.flatMap((r) => [r.match_a, r.match_b]));
  const name = (w: string, fallback: string) => {
    const p = names.get(w);
    return p ? displayName(p) : fallback || w;
  };
  const firm = rows.filter((r) => r.says === "opposite" && r.applied === "yes").length;
  const dropped = rows.filter((r) => r.applied === "no").length;

  return (
    <>
      <h1>{displayName(person)}: what put a segment on a copy</h1>
      <p>
        <Link href={`/person/${encodeURIComponent(who)}/sides`}>Chromosomes by side</Link>
        {" · "}
        <Link href={`/person/${encodeURIComponent(who)}`}>Back to the profile</Link>
      </p>
      {error && <ApiProblem error={error} />}
      <p>
        Every pair of overlapping segments whose two matches have been compared with each
        other. Sharing the stretch puts them on the same copy of this chromosome; being
        compared and sharing none of it puts them on opposite copies, which is the stronger
        statement, since two matches sharing DNA may well be related to each other rather than
        through this tester. Pairs that were never compared say nothing and are not here, and
        neither are pairs known only by a total, where nobody has looked at which stretches
        they share.
      </p>
      {(match || chr) && (
        <p className="muted small">
          Showing {match ? `statements about ${name(match, match)}` : "every statement"}
          {chr && ` on chromosome ${chr}`}.{" "}
          <Link href={`/person/${encodeURIComponent(who)}/side-evidence`}>Show all</Link>
        </p>
      )}
      {rows.length === 0 ? (
        <p>Nothing to show: no two of these matches have been compared over the same stretch.</p>
      ) : (
        <>
          <p className="muted small">
            {rows.length} statement{rows.length === 1 ? "" : "s"}, {firm} of them a comparison
            that found nothing{dropped > 0 && `, ${dropped} dropped for contradicting one already in`}.
          </p>
          <div className="table-wrap">
            <table className="results">
              <thead>
                <tr>
                  <th>Chr</th><th>In common (Mb)</th><th>cM</th>
                  <th>One</th><th>The other</th><th>Says</th><th>Used</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.chromosome}-${r.start_pos}-${r.match_a}-${r.match_b}`}>
                    <td>{r.chromosome}</td>
                    <td>{mb(r.start_pos)}–{mb(r.end_pos)}</td>
                    <td>{r.overlap_cm}</td>
                    <td>
                      <Link href={`/person/${encodeURIComponent(who)}/side-evidence?match=${encodeURIComponent(r.match_a)}`}>
                        {name(r.match_a, r.name_a)}
                      </Link>
                      <span className="muted small"> {r.a_cm} cM{r.cluster_a && ` · ${r.cluster_a}`}</span>
                    </td>
                    <td>
                      <Link href={`/person/${encodeURIComponent(who)}/side-evidence?match=${encodeURIComponent(r.match_b)}`}>
                        {name(r.match_b, r.name_b)}
                      </Link>
                      <span className="muted small"> {r.b_cm} cM{r.cluster_b && ` · ${r.cluster_b}`}</span>
                    </td>
                    <td>{r.says === "same" ? "same copy" : "opposite copies"}</td>
                    <td>{r.applied === "yes" ? "yes" : "no, contradicted"}</td>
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
