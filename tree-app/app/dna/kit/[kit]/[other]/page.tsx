import type { Metadata } from "next";
import Link from "next/link";
import ApiProblem from "@/components/ApiProblem";
import { api, ApiError } from "@/lib/api";

type Params = Promise<{ kit: string; other: string }>;
export const metadata: Metadata = { title: "Shared segments" };

interface Segment { chromosome: string; start_pos: string; end_pos: string; cm: string; snps: string }

export default async function SharedSegments({ params }: { params: Params }) {
  const { kit, other } = await params;
  let segs: Segment[] = [];
  let error: ApiError | null = null;
  try {
    segs = await api<Segment[]>(`/kits/${kit}/matches/${other}`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    error = e;
  }
  const total = segs.filter((s) => s.chromosome !== "23" && s.chromosome !== "X")
    .reduce((t, s) => t + Number(s.cm), 0);

  return (
    <>
      <h1>Shared segments: <Link href={`/dna/kit/${kit}`}>{kit}</Link> and <Link href={`/dna/kit/${other}`}>{other}</Link></h1>
      {error ? <ApiProblem error={error} /> : (
        <>
          <p><Link href={`/dna/paint?base=${kit.toUpperCase()}&kits=${other.toUpperCase()}`}>Paint on the chromosomes</Link></p>
          <p className="muted small">{segs.length} segment{segs.length === 1 ? "" : "s"}, {total.toFixed(1)} cM on the autosomes (cM as the site reported them, unscaled).</p>
          <table className="results narrow">
            <thead><tr><th>Chr</th><th>Start</th><th>End</th><th>cM</th><th>SNPs</th></tr></thead>
            <tbody>
              {segs.map((s, i) => (
                <tr key={i}>
                  <td>{s.chromosome === "23" ? "X" : s.chromosome}</td>
                  <td>{Number(s.start_pos).toLocaleString()}</td>
                  <td>{Number(s.end_pos).toLocaleString()}</td>
                  <td>{s.cm}</td>
                  <td>{s.snps}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}
