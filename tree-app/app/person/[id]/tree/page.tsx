import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import PedigreeChart, { type Place } from "@/components/PedigreeChart";
import PersonLink from "@/components/PersonLink";
import { api, getPerson } from "@/lib/api";

type Params = Promise<{ id: string }>;
type SP = Promise<Record<string, string | undefined>>;
export const metadata: Metadata = { title: "Pedigree" };

const CHOICES = [3, 4, 5, 6, 7, 8];

export default async function TreePage({ params, searchParams }: { params: Params; searchParams: SP }) {
  const id = decodeURIComponent((await params).id);
  const g = Math.min(8, Math.max(2, Number((await searchParams).g) || 5));
  const p = await getPerson(id);
  if (!p) notFound();
  if (p.wikitree_id !== id) redirect(`/person/${encodeURIComponent(p.wikitree_id)}/tree?g=${g}`);
  const rows = await api<Place[]>(`/people/${p.wikitree_id}/pedigree`, { query: { generations: g } });

  const known = rows.length, slots = 2 ** g - 1;
  const distinct = new Set(rows.map((r) => r.wikitree_id)).size;

  return (
    <>
      <h1>Pedigree of <PersonLink p={p} /></h1>
      <p className="muted small">
        <Link href={`/person/${p.wikitree_id}`}>Back to profile</Link> · Generations:{" "}
        {CHOICES.map((c) => c === g ? <strong key={c}> {c} </strong> : <Link key={c} href={`?g=${c}`}> {c} </Link>)}
        {" "}· {known} of {slots} places known
        {distinct < known && <>, {distinct} different people (pedigree collapse: hover a ×N to see the others)</>}
      </p>
      <PedigreeChart rows={rows} generations={g} />
    </>
  );
}
