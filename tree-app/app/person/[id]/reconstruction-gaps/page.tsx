import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ApiProblem from "@/components/ApiProblem";
import CopyButton from "@/components/CopyButton";
import { api, ApiError, getPeople, getPerson } from "@/lib/api";
import { displayName } from "@/lib/people";

export const metadata: Metadata = { title: "Comparisons that would decide a segment" };

type Params = Promise<{ id: string }>;

interface Gap {
  match_a: string; match_b: string; kits_a: string; kits_b: string; forks: string; at: string;
}

/** The kits of one side, as the API writes them: "A123456 (GEDmatch)". */
const kits = (s: string) =>
  s.split(";").filter(Boolean).map((k) => {
    const m = /^(.*) \(([^)]*)\)$/.exec(k);
    return m ? { ref: m[1], site: m[2] } : { ref: k, site: "" };
  });

const gedOf = (s: string) => kits(s).filter((k) => k.site === "GEDmatch").map((k) => k.ref);

/** Runs of GEDmatch's Multiple Kit Analysis that cover every pair here.
 *
 * That tool compares the first kit in the list with every other one, so a run settles every
 * wanted pair its first kit is in. Picked greedily, the kit in the most pairs going first,
 * which is what the API does when it plans a whole tag group (plan_runs in matches.py). */
function runs(pairs: [string, string][]) {
  let left = pairs.filter(([a, b]) => a !== b);
  const out: { first: string; list: string[]; pairs: number }[] = [];
  while (left.length) {
    const count = new Map<string, number>();
    for (const p of left) for (const k of p) count.set(k, (count.get(k) ?? 0) + 1);
    const first = [...count.keys()].sort((x, y) => (count.get(y)! - count.get(x)!) || x.localeCompare(y))[0];
    const mine = left.filter((p) => p.includes(first));
    out.push({
      first,
      list: [first, ...[...new Set(mine.map(([a, b]) => (a === first ? b : a)))].sort()],
      pairs: mine.length,
    });
    left = left.filter((p) => !p.includes(first));
  }
  return out;
}

export default async function Gaps({ params }: { params: Params }) {
  const { id } = await params;
  const who = decodeURIComponent(id);
  const person = await getPerson(who);
  if (!person) notFound();

  let rows: Gap[] = [];
  let error: ApiError | null = null;
  try {
    rows = await api<Gap[]>(`/people/${encodeURIComponent(who)}/reconstruction-gaps`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    error = e;
  }
  const names = await getPeople(rows.flatMap((r) => [r.match_a, r.match_b, ...r.at.split(";")]));
  const name = (w: string) => {
    const p = names.get(w);
    return p ? displayName(p) : w;
  };

  // Every kit pair GEDmatch could settle in bulk: both sides need a kit there, and a person
  // with two kits on it needs both compared, so every combination of the two sides is wanted.
  const wanted: [string, string][] = [];
  const onlyOnePage: Gap[] = [];
  for (const r of rows) {
    const [a, b] = [gedOf(r.kits_a), gedOf(r.kits_b)];
    if (a.length && b.length) for (const x of a) for (const y of b) wanted.push([x, y]);
    else onlyOnePage.push(r);
  }
  const plan = runs(wanted);

  return (
    <>
      <h1>{displayName(person)}: comparisons that would decide a segment</h1>
      <p><Link href={`/person/${encodeURIComponent(who)}`}>Back to the profile</Link></p>
      {error && <ApiProblem error={error} />}
      <p>
        Where a match is related two ways and their lines part above an ancestor, a third
        person on only one of those lines can say which way a stretch came, but only if they
        share it with the match as well as with this tester. These pairs have never been
        compared. Downloading them and running the reconstruction again will place more DNA.
      </p>
      {rows.length === 0 ? (
        <p>No comparison is standing in the way: every tie here is held up by something else.</p>
      ) : (
        <>
          {plan.length > 0 && (
            <>
              <h2>GEDmatch: {plan.length} list{plan.length === 1 ? "" : "s"} to paste</h2>
              <p>
                {wanted.length} kit pair{wanted.length === 1 ? "" : "s"} to compare, in{" "}
                {plan.length} run{plan.length === 1 ? "" : "s"} of Multiple Kit Analysis. Each
                run compares the first kit in its list with every other kit in it, so paste one
                list per run, keeping the order.
              </p>
              {plan.map((r) => (
                <div key={r.first}>
                  <p className="muted small">
                    {r.first} against {r.list.length - 1} other
                    {r.list.length === 2 ? "" : "s"} — settles {r.pairs} pair
                    {r.pairs === 1 ? "" : "s"}
                  </p>
                  <div className="copy-box">
                    <code>{r.list.join(",")}</code>
                    <CopyButton text={r.list.join(",")} />
                  </div>
                </div>
              ))}
              <p>
                <Link href={`/dna/upload?kits=${plan.flatMap((r) => r.list).join(",")}`}>
                  Upload the files
                </Link>{" "}
                once the runs are done.
              </p>
            </>
          )}
          <h2>Every pair, and what it would settle</h2>
          {onlyOnePage.length > 0 && (
            <p>
              {plan.length > 0 && "The lists above cover the rest. "}
              {onlyOnePage.length} of these pair{onlyOnePage.length === 1 ? " has" : "s have"} a
              side that isn&apos;t on GEDmatch, so {onlyOnePage.length === 1 ? "it is" : "each is"}{" "}
              a match page of its own.
            </p>
          )}
          <div className="table-wrap">
            <table className="results">
              <thead>
                <tr><th>Compare</th><th>With</th><th>Would settle</th><th /></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.match_a}-${r.match_b}`}>
                    <td>
                      <Link href={`/person/${encodeURIComponent(r.match_a)}`}>{name(r.match_a)}</Link>
                      <span className="muted small"> {kits(r.kits_a).map((k) => k.ref).join(", ")}</span>
                    </td>
                    <td>
                      <Link href={`/person/${encodeURIComponent(r.match_b)}`}>{name(r.match_b)}</Link>
                      <span className="muted small"> {kits(r.kits_b).map((k) => k.ref).join(", ")}</span>
                    </td>
                    <td>{r.at.split(";").map(name).join(", ")}</td>
                    <td>
                      <Link href={`/dna/upload?kits=${[...kits(r.kits_a), ...kits(r.kits_b)].map((k) => k.ref).join(",")}`}>
                        Upload its file
                      </Link>
                    </td>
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
