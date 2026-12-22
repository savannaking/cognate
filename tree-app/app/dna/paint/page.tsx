import type { Metadata } from "next";
import Link from "next/link";
import ApiProblem from "@/components/ApiProblem";
import ChromosomePainter, { type PaintRow, type SideRow } from "@/components/ChromosomePainter";
import { api, ApiError, list } from "@/lib/api";
import { kitName, kitRef, SEGMENT_SITES, type Kit } from "@/lib/kits";

export const metadata: Metadata = { title: "Chromosome painter" };

type SP = Promise<Record<string, string | string[] | undefined>>;

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
const many = (v: string | string[] | undefined) => (Array.isArray(v) ? v : v ? [v] : []);

// Everything the view shows is in the URL (base, tag, kits, chr, min_cm), so a view can be
// bookmarked, and Back undoes a change. The base is a person (a WikiTree ID: all their
// GEDmatch, MyHeritage and 23andMe kits as one) or, from an older link, a single kit.
export default async function PaintPage({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const rawBase = one(sp.base).trim();
  const base = /-\d+$/.test(rawBase) ? rawBase : rawBase.toUpperCase();
  const tags = many(sp.tag);
  const kits = one(sp.kits);
  const chr = one(sp.chr);
  const minCm = one(sp.min_cm) || "7";

  const all = await api<Kit[]>("/kits/all");
  const allTags = [...new Set(all.flatMap((k) => list(k.tags)))].sort((a, b) => a.localeCompare(b));
  const segKits = all.filter((k) => SEGMENT_SITES.includes(k.site));
  const options = segKits.map((k) => ({
    ref: kitRef(k), name: kitName(k), wikitree_id: k.wikitree_id, site: k.site,
  })).sort((a, b) => a.name.localeCompare(b.name) || a.ref.localeCompare(b.ref));
  // one entry per person with a kit that can have segments
  const people = [...new Map(segKits.filter((k) => k.wikitree_id).map((k) => [k.wikitree_id, {
    id: k.wikitree_id, name: kitName(k) || k.wikitree_id,
  }])).values()].sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));

  let rows: PaintRow[] = [];
  let sides: SideRow[] = [];
  let error: ApiError | null = null;
  if (base) {
    const q = new URLSearchParams({ base, min_cm: minCm });
    for (const t of tags) q.append("tag", t);
    if (kits) q.set("kits", kits);
    if (chr) q.set("chromosomes", chr);
    try {
      rows = await api<PaintRow[]>(`/segments/paint?${q}`);
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      error = e;
    }
    // which copy of each chromosome the segments sit on, from the matches' comparisons with
    // each other. They are worked out per person, so a link to one kit (an older one, or a
    // kit with nobody on it yet) is read through the kit's person; 404 means nothing has
    // been sorted yet and the painter simply colours by size.
    const whose = /-\d+$/.test(base)
      ? base
      : segKits.find((k) => kitRef(k) === base)?.wikitree_id ?? "";
    if (whose) {
      try {
        sides = await api<SideRow[]>(`/people/${encodeURIComponent(whose)}/segment-sides`);
      } catch (e) {
        if (!(e instanceof ApiError)) throw e;
      }
    }
  }

  return (
    <>
      <h1>Chromosome painter</h1>
      <p><Link href="/dna">Back to DNA tests</Link></p>
      <ChromosomePainter
        rows={rows} kits={options} people={people} tags={allTags} sides={sides}
        view={{ base, tags, kits, chr, minCm }} failed={!!error}
      />
      {error && <ApiProblem error={error} />}
    </>
  );
}
