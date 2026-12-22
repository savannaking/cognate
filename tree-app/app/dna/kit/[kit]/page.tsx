import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ActionForm from "@/components/ActionForm";
import KitFields from "@/components/KitFields";
import PersonLink from "@/components/PersonLink";
import { api, ApiError, getPeople, list } from "@/lib/api";
import { hasMatches, kitName, kitRef, siteLabel, type KitDetail, type Match } from "@/lib/kits";
import { updateKit } from "../../actions";

type Params = Promise<{ kit: string }>;
type SP = Promise<Record<string, string | undefined>>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  return { title: `Kit ${decodeURIComponent((await params).kit)}` };
}

export default async function KitPage({ params, searchParams }: { params: Params; searchParams: SP }) {
  const ref = decodeURIComponent((await params).kit);
  const sp = await searchParams;
  let k: KitDetail;
  try {
    [k] = await api<KitDetail[]>(`/kits/${encodeURIComponent(ref)}`);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 400)) notFound();
    throw e;
  }
  const matches = hasMatches(k) ? await api<Match[]>(`/kits/${kitRef(k)}/matches`, { query: { tag: sp.tag } }) : [];
  const shared = matches.filter((m) => Number(m.total_cm) > 0 || m.result === "segments");
  const none = matches.length - shared.length;
  const people = await getPeople([k.wikitree_id, ...shared.map((m) => m.wikitree_id)].filter(Boolean));

  return (
    <>
      <h1>{k.site || "Kit"} {kitRef(k)} {kitName(k) && <span className="muted">· {kitName(k)}</span>}</h1>
      <dl className="vitals">
        <dt>Person</dt>
        <dd>{k.wikitree_id ? <PersonLink p={people.get(k.wikitree_id)} id={k.wikitree_id} /> : <span className="muted">not in the tree</span>}</dd>
        <dt>Site</dt><dd>{k.site || <span className="muted">{siteLabel(k.site)}</span>}</dd>
        {k.ancestry_id && <><dt>Ancestry test ID</dt><dd>{k.ancestry_id}</dd></>}
        {k.ftdna_kit && <><dt>FTDNA kit</dt><dd>{k.ftdna_kit}</dd></>}
        {k.mh_id && <><dt>MyHeritage kit ID</dt><dd>{k.mh_id}</dd></>}
        {k.y_haplogroup && <><dt>Y haplogroup</dt><dd>{k.y_haplogroup}</dd></>}
        {k.mt_haplogroup && <><dt>mtDNA haplogroup</dt><dd>{k.mt_haplogroup}</dd></>}
        {k.tags && <><dt>Tags</dt><dd>{list(k.tags).map((t) => <Link key={t} className="tag" href={`/dna?tag=${encodeURIComponent(t)}`}>{t}</Link>)} <span className="muted small">(the person&apos;s)</span></dd></>}
        {k.notes && <><dt>Notes</dt><dd className="notes">{k.notes}</dd></>}
      </dl>

      <details className="edit-box">
        <summary>Edit kit</summary>
        <ActionForm action={updateKit}>
          <input type="hidden" name="kit" value={kitRef(k)} />
          <KitFields k={k} fixedSite />
        </ActionForm>
      </details>

      {hasMatches(k) && (
        <>
          <h2>Matches on {k.site} ({shared.length})</h2>
          <p><Link href={`/dna/paint?base=${kitRef(k)}${sp.tag ? `&tag=${encodeURIComponent(sp.tag)}` : ""}`}>Paint these matches on the chromosomes</Link></p>
          <form action="" className="inline-form">
            <label>Only kits tagged <input name="tag" defaultValue={sp.tag ?? ""} /></label>
            <button type="submit" className="secondary">Filter</button>
          </form>
          {none > 0 && (
            <details className="muted small">
              <summary>Also compared with {none} kit{none === 1 ? "" : "s"} sharing nothing</summary>
              <ul>
                {matches.filter((m) => !shared.includes(m)).map((m) => (
                  <li key={m.ged_id}>
                    <Link href={`/dna/kit/${m.ged_id}`}>{m.ged_id}</Link>{kitName(m) && ` · ${kitName(m)}`}
                    {m.checked && <> · checked {m.checked}</>}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {shared.length === 0 ? <p className="muted small">No shared DNA stored for this kit yet.</p> : (
            <div className="table-wrap">
              <table className="results">
                <thead><tr><th>Kit</th><th>Name</th><th>Person</th><th>Total cM</th><th>Longest</th><th>Segments</th><th>X cM</th></tr></thead>
                <tbody>
                  {shared.map((m) => (
                    <tr key={m.ged_id}>
                      <td><Link href={`/dna/kit/${m.ged_id}`}>{m.ged_id}</Link></td>
                      <td>{kitName(m)}</td>
                      <td>{m.wikitree_id && <PersonLink p={people.get(m.wikitree_id)} id={m.wikitree_id} />}</td>
                      <td>{m.result === "segments" || Number(m.total_cm) > 0
                        ? <Link href={`/dna/kit/${kitRef(k)}/${m.ged_id}`}>{m.total_cm}</Link>
                        : <span className="muted">{m.result}</span>}</td>
                      <td>{m.longest_cm}</td>
                      <td>{m.segments}</td>
                      <td>{m.x_cm}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </>
  );
}
