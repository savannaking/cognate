import type { Metadata } from "next";
import Link from "next/link";
import ApiProblem from "@/components/ApiProblem";
import CopyButton from "@/components/CopyButton";
import { api, ApiError } from "@/lib/api";

export const metadata: Metadata = { title: "Kits to compare" };

type SP = Promise<Record<string, string | undefined>>;

interface Plan {
  site: string;
  tag: string;
  kit_count: number;
  missing_pairs: number;
  // GEDmatch: one list of kits, worked through in runs of Multiple Kit Analysis
  kits?: string[];
  runs?: { run: number; first: string; new_pairs: number; who: string; wikitree_id: string | null }[];
  // a site where a match page is one pair (MyHeritage): your own tests, and what each kit needs
  mine?: { kit: string; who: string }[];
  downloads?: { kit: string; who: string; from: string[] }[];
}

export default async function Compare({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const tag = sp.tag ?? "";
  const site = sp.site ?? "GEDmatch";
  let plan: Plan | null = null;
  let error: ApiError | null = null;
  try {
    plan = await api<Plan>("/comparisons/plan", { query: { tag, site } });
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    error = e;
  }

  return (
    <>
      <h1>Kits to compare{plan && `: ${plan.site} · ${plan.tag}`}</h1>
      <p><Link href="/dna">Back to DNA tests</Link></p>
      {error && <ApiProblem error={error} />}
      {plan?.downloads && (
        <>
          <p>
            A MyHeritage match page is one pair, so there is one download per pair. Your own tests there:{" "}
            {plan.mine?.map((m) => `${m.kit} ${m.who}`).join(", ")}. Open each kit&apos;s match page from
            the test listed and import the file — the kits are read off the file&apos;s own names. Tags are
            on people, so a kit is in the {plan.tag} group through the person it belongs to.
          </p>
          {plan.downloads.length === 0
            ? plan.kit_count === 0
              ? <p>No MyHeritage kit outside your own tests there belongs to anyone tagged {plan.tag}.</p>
              : <p>All {plan.kit_count} {plan.tag} kit{plan.kit_count === 1 ? "" : "s"} on MyHeritage
                  {plan.kit_count === 1 ? " has" : " have"} been compared with your own tests there.</p>
            : (
              <>
                <p>{plan.missing_pairs} match page{plan.missing_pairs === 1 ? "" : "s"} to download,
                  for {plan.downloads.length} kit{plan.downloads.length === 1 ? "" : "s"}
                  {plan.kit_count > plan.downloads.length && ` of the ${plan.kit_count} on the site`}.</p>
                <div className="table-wrap">
                  <table className="results">
                    <thead><tr><th>Kit</th><th>Who</th><th>Download against</th><th /></tr></thead>
                    <tbody>
                      {plan.downloads.map((d) => (
                        <tr key={d.kit}>
                          <td><Link href={`/dna/kit/${d.kit}`}>{d.kit}</Link></td>
                          <td>{d.who}</td>
                          <td>{d.from.join(", ")}</td>
                          <td><Link href={`/dna/upload?match=${encodeURIComponent(d.kit)}${d.from.length === 1 ? `&mine=${encodeURIComponent(d.from[0])}` : ""}`}>Upload its file</Link></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
        </>
      )}
      {plan?.runs && plan.runs.length === 0 && (
        <p>All {plan.kit_count * (plan.kit_count - 1) / 2} pairs among the {plan.kit_count} {plan.tag} kits are compared.</p>
      )}
      {plan?.runs && plan.kits && plan.runs.length > 0 && (
        <>
          <p>
            {plan.missing_pairs} pairs still to compare among the {plan.kit_count} {plan.tag} kits,
            in {plan.runs.length} run{plan.runs.length === 1 ? "" : "s"} of GEDmatch&apos;s Multiple Kit Analysis.
            Each run compares its first kit with every other kit in the list.
          </p>
          <h2>Kit list ({plan.kits.length})</h2>
          <div className="copy-box">
            <code>{plan.kits.join(",")}</code>
            <CopyButton text={plan.kits.join(",")} />
          </div>
          <h2>Runs</h2>
          <div className="table-wrap">
            <table className="results">
              <thead><tr><th>Run</th><th>First kit</th><th>New pairs</th><th>Who</th><th>List for this run</th><th /></tr></thead>
              <tbody>
                {plan.runs.map((r) => {
                  const kits = [r.first, ...(plan.kits ?? []).filter((k) => k !== r.first)].join(",");
                  return (
                    <tr key={r.run}>
                      <td>{r.run}</td>
                      <td><Link href={`/dna/kit/${r.first}`}>{r.first}</Link></td>
                      <td>{r.new_pairs}</td>
                      <td>{r.wikitree_id ? <Link href={`/person/${r.wikitree_id}`}>{r.who}</Link> : r.who}</td>
                      <td><CopyButton text={kits} label="Copy list" /></td>
                      <td><Link href={`/dna/upload?kits=${kits}`}>Upload its file</Link></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
