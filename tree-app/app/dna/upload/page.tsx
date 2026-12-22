import type { Metadata } from "next";
import Link from "next/link";
import SegmentUpload from "@/components/SegmentUpload";
import { api } from "@/lib/api";
import { kitName, kitRef, myKits, type KitDetail } from "@/lib/kits";

export const metadata: Metadata = { title: "Upload segment file" };

type SP = Promise<Record<string, string | undefined>>;

/** The kit a link opened the page for (?match=), with its tester's name; null if it isn't found. */
async function linkedKit(ref: string) {
  try {
    const [k] = await api<KitDetail[]>(`/kits/${encodeURIComponent(ref)}`);
    return k ? { kit: kitRef(k), who: kitName(k), site: k.site } : null;
  } catch {
    return null;
  }
}

export default async function Upload({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const kits = sp.kits ?? "";
  const mine = (await Promise.all(["MyHeritage", "23andMe"].map(myKits))).flat()
    .map((k) => ({ kit: kitRef(k), who: kitName(k), site: k.site }));
  const match = sp.match ? await linkedKit(sp.match) : null;
  const defaultMine = mine.some((m) => m.kit === sp.mine) ? sp.mine : "";
  return (
    <>
      <h1>Upload segment file{match && `: ${match.kit}${match.who ? ` · ${match.who}` : ""}`}</h1>
      {match ? (
        <p className="help">
          The {match.site} match page&apos;s shared segments for this kit. The two kits are read off
          the names in the file; where a name isn&apos;t recognised, the kits below are used. Check
          first, then import. Nothing is written if anything is wrong, and segments already stored
          are skipped. If the match page shows no shared segments, tick No match instead of
          choosing a file: the pair is recorded as checked today and sharing nothing.{" "}
          <Link href={`/dna/kit/${match.kit}`}>Back to the kit</Link>
        </p>
      ) : (
        <p className="help">
          A GEDmatch Multiple Kit Analysis download, or a MyHeritage match page&apos;s shared segments.
          GEDmatch compares the first kit in the list with every other kit, so each of those pairs missing
          from the file is recorded as sharing nothing; the list must be the one the file was run with. A
          MyHeritage file is one pair and says nothing about sharing nothing; its two kits are read off the
          two names in the file, so there is nothing to type (the file has to come from one of your own tests,
          and the match needs a MyHeritage kit whose person or notes carry that name). Check first, then
          import. Nothing is written if anything is wrong, and segments already stored are skipped.
          A MyHeritage match page with no shared segments has no file: tick No match and give the
          two kits, and the pair is recorded as checked today and sharing nothing. 23andMe has no
          download: open DNA Relatives, compare yourself with up to three relatives, and save the
          page (Ctrl+S, single file .mhtml); upload that. Its segment table is read like a
          MyHeritage file, one pair per relative, the kits found by the names on it (each relative
          needs a 23andMe kit whose person or notes carry the name shown there).{" "}
          <Link href="/dna">Back to DNA tests</Link>
        </p>
      )}
      {sp.match && !match && <div className="problem" role="alert">No kit {sp.match} in the database.</div>}
      <SegmentUpload defaultKits={kits} myKits={mine} match={match} defaultMine={defaultMine} />
    </>
  );
}
