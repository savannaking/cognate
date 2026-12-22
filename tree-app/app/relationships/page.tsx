import type { Metadata } from "next";
import Link from "next/link";
import ApiProblem from "@/components/ApiProblem";
import PersonPicker from "@/components/PersonPicker";
import { api, ApiError, getPerson, type Person } from "@/lib/api";
import { displayName } from "@/lib/people";

export const metadata: Metadata = { title: "Relationships" };

type SP = Promise<Record<string, string | undefined>>;

interface Line {
  rank: string;
  relationship: string;
  half: string;
  ancestors: string;
  names: string;
  a_gens: string;
  b_gens: string;
  a_side: string;
  b_side: string;
  a_paths: string;
  b_paths: string;
}

interface Generation {
  generation: string;
  slots: string;
  known: string;
  percent: string;
  distinct_people: string;
}

const ids = (v: string) => v.split("+").filter(Boolean);

function Completeness({ who, rows }: { who: string; rows: Generation[] }) {
  return (
    <table className="results">
      <thead><tr><th>Gen</th><th>Known</th><th>Of</th><th>Full</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${who}-${r.generation}`}>
            <td>{r.generation}</td>
            <td>{r.known}</td>
            <td>{r.slots}</td>
            <td>{r.percent}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default async function Relationships({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const a = sp.a ?? "";
  const b = sp.b ?? "";
  const generations = Number(sp.generations ?? 10);

  let lines: Line[] | null = null;
  let error: ApiError | null = null;
  let people: (Person | null)[] = [];
  let trees: Generation[][] = [];
  if (a && b) {
    try {
      [lines, people, trees] = await Promise.all([
        api<Line[]>("/relationships", { query: { a, b } }),
        Promise.all([getPerson(a), getPerson(b)]),
        Promise.all([a, b].map((w) =>
          api<Generation[]>(`/people/${encodeURIComponent(w)}/tree-completeness`,
                            { query: { generations } }))),
      ]);
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      error = e;
    }
  }
  const [pa, pb] = people;
  const nameOf = (p: Person | null, fallback: string) => (p ? displayName(p) : fallback);

  return (
    <>
      <h1>Relationships</h1>
      <p>
        Every line two people share, closest first, with how complete each of their trees is.
        A line through one person rather than a couple is a half relationship, and is the only
        kind that can name one ancestor rather than two.
      </p>

      <form className="search-form" action="/relationships">
        <PersonPicker name="a" label="First person" defaultValue={a} />
        <PersonPicker name="b" label="Second person" defaultValue={b} />
        <button type="submit">Find</button>
      </form>

      {error && <ApiProblem error={error} />}

      {lines && (
        <>
          <h2>
            {nameOf(pa, a)} and {nameOf(pb, b)}
          </h2>
          {lines.length === 0 ? (
            <p>No common ancestor in the tree, so no relationship can be shown.</p>
          ) : (
            <>
              <p>
                {lines.length === 1
                  ? "One shared line."
                  : `${lines.length} shared lines. A segment they share could have come down any of them, which is what makes attribution hard here.`}
              </p>
              <div className="table-wrap">
                <table className="results">
                  <thead>
                    <tr>
                      <th>Relationship</th>
                      <th>Through</th>
                      <th>Half</th>
                      <th>Gens</th>
                      <th>Sides</th>
                      <th>Paths</th>
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((r) => (
                      <tr key={r.rank}>
                        <td>{r.relationship}</td>
                        <td>
                          {ids(r.ancestors).map((w, i) => (
                            <span key={w}>
                              {i > 0 && " + "}
                              <Link href={`/person/${encodeURIComponent(w)}`}>
                                {r.names.split(" + ")[i] || w}
                              </Link>
                            </span>
                          ))}
                        </td>
                        <td>{r.half === "yes" ? "half" : r.half === "no" ? "" : "direct"}</td>
                        <td>{r.a_gens} / {r.b_gens}</td>
                        <td>
                          {[r.a_side, r.b_side].map((s, i) => (
                            <span key={i} className="muted">
                              {i > 0 && " / "}
                              {ids(s).join(" + ") || "—"}
                            </span>
                          ))}
                        </td>
                        <td>{r.a_paths} / {r.b_paths}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="small muted">
                Gens and sides read as {nameOf(pa, a)} / {nameOf(pb, b)}: generations up to the
                line&apos;s head, then the parent the line comes through. Paths above 1 mean that
                person&apos;s own tree reaches the head more than one way.
              </p>
            </>
          )}

          <h2>How complete their trees are</h2>
          <p className="small">
            One shared line is only evidence of a single line when the trees are full enough to
            rule the others out. Thin generations below mean unfound lines, not absent ones.
          </p>
          <div className="actions">
            {[a, b].map((w, i) => (
              <div key={w}>
                <h3>{nameOf(i === 0 ? pa : pb, w)}</h3>
                <Completeness who={w} rows={trees[i] ?? []} />
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}
