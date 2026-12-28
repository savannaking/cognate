import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import PersonLink from "@/components/PersonLink";
import { api, getPeople, getPerson, isPlaceholder, list, yes, type PersonWikiTree, type Summary } from "@/lib/api";
import { formatDate, formatMoment, lifespan, yearOf } from "@/lib/dates";
import ActionForm from "@/components/ActionForm";
import FetchNote from "@/components/FetchNote";
import TagPicker from "@/components/TagPicker";
import { MinCmField, MinCmInput, MinCmProvider } from "@/components/MinCm";
import { hasMatches, kitRef, kitTags, personKits, siteLabel } from "@/lib/kits";
import { displayName, getCategories, getMarriages } from "@/lib/people";
import { reconstructAncestors, saveNotes, tagPerson } from "../actions";
import { fetchPerson } from "../../wikitree/actions";

type Params = Promise<{ id: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const p = await getPerson(decodeURIComponent((await params).id));
  return { title: p ? `${displayName(p)} ${lifespan(p.birth_date, p.death_date)}`.trim() : "Not found" };
}

export default async function PersonPage({ params }: { params: Params }) {
  const id = decodeURIComponent((await params).id);
  const p = await getPerson(id);
  if (!p) notFound();
  if (p.wikitree_id !== id) redirect(`/person/${encodeURIComponent(p.wikitree_id)}`);
  const w = p.wikitree_id;
  const priv = yes(p.private);
  // from WikiTree, or entered by WikiTree ID and waiting for their profile
  const onWikiTree = !priv || (!yes(p.is_living) && !isPlaceholder(w));

  const [fatherP, motherP, marriages, wtCategories, kits, available, wt] = await Promise.all([
    p.father ? getPerson(p.father) : null,
    p.mother ? getPerson(p.mother) : null,
    priv ? [] : getMarriages(w),
    priv ? [] : getCategories(w),
    personKits(w),
    kitTags(),
    onWikiTree ? api<PersonWikiTree>(`/people/${encodeURIComponent(w)}/wikitree`) : null,
  ]);
  // has anything been assigned to this person, and can a reconstruction be run from them?
  const reconstructions = await api<{ ancestor: string; cm: string; segments: string }[]>("/reconstructions")
    .catch(() => []);
  const mine = reconstructions.find((r) => r.ancestor.toLowerCase() === w.toLowerCase());
  const children = list(p.children);
  const siblings = [...new Set([...list(fatherP?.children), ...list(motherP?.children)])].filter((x) => x !== w);
  const known = await getPeople([p.father, p.mother, ...children, ...siblings, ...marriages.map((m) => m.spouse)]);
  // the children's other parents, so each child is listed under the couple
  const coParents = [...known.values()].filter((c) => children.includes(c.wikitree_id))
    .map((c) => (c.father === w ? c.mother : c.father)).filter(Boolean);
  const more = await getPeople(coParents.filter((x) => !known.has(x)));
  more.forEach((v, k) => known.set(k, v));

  const byOther = new Map<string, Summary[]>();
  for (const c of children) {
    const kid = known.get(c);
    const other = kid ? (kid.father === w ? kid.mother : kid.father) : "";
    byOther.set(other, [...(byOther.get(other) ?? []), kid ?? ({ wikitree_id: c } as Summary)]);
  }
  for (const kids of byOther.values()) kids.sort((a, b) => (a.birth_date || "9999").localeCompare(b.birth_date || "9999"));
  const spouses = [...new Set([...marriages.map((m) => m.spouse), ...[...byOther.keys()].filter(Boolean)])];
  const living = yes(p.is_living);
  const childRole = p.sex === "F" ? "mother" : "father";

  const matched = kits.some((k) => hasMatches(k));
  const fetching = wt?.fetch?.state === "queued" || wt?.fetch?.state === "running";
  const addParent = (role: "father" | "mother") => wt?.[`${role}_on_wikitree`]
    ? <span className="muted">{role} is on WikiTree, {fetching ? "not here yet" : "but not here: still being fetched, or a private profile"}</span>
    : <Link className="muted" href={`/person/new?child=${w}&role=${role}`}>+ add {role}</Link>;
  const parentLink = (id: string) => {
    const q = known.get(id);
    const born = yearOf(q?.birth_date);
    return (
      <>
        <Link className="parent-link" href={`/person/${id}`}>{q ? displayName(q) : id}</Link>
        {q && !q.given_names && <span className="muted small"> {id}</span>}
        {born && <span className="muted small"> b. {born}</span>}
      </>
    );
  };

  return (
    <div className="person-page">
      <div className="person-main">
        <section className="panel profile-card">
          <div className="profile-meta">
            {w}
            {!isPlaceholder(w) && <> · <a href={`https://www.wikitree.com/wiki/${w}`} target="_blank" rel="noreferrer">View on WikiTree</a></>}
          </div>
          <h1 className="person-name">{displayName(p)}</h1>

          <dl className="stats">
            <div className="stat">
              <dt>Born</dt>
              <dd>{formatDate(p.birth_date) || <span className="muted">unknown</span>}
                {p.birth_place && <span className="place">in {p.birth_place}</span>}</dd>
            </div>
            <div className="stat">
              <dt>Died</dt>
              <dd>{formatDate(p.death_date) || <span className="muted">{living ? "living" : "unknown"}</span>}
                {p.death_place && <span className="place">in {p.death_place}</span>}</dd>
            </div>
            <div className="stat">
              <dt>Sex</dt>
              <dd>{p.sex === "M" ? "male" : p.sex === "F" ? "female" : <span className="muted">unknown</span>}</dd>
            </div>
          </dl>

          {wt && (
            <div className="wikitree-line">
              {wt.fetched_at && <span className="muted small">Updated from WikiTree {formatMoment(wt.fetched_at)}</span>}
              {wt.on && !fetching && (
                <ActionForm action={fetchPerson} submit={wt.fetched_at ? "Refresh from WikiTree" : "Get from WikiTree"} busyLabel="Asking…">
                  <input type="hidden" name="id" value={w} />
                </ActionForm>
              )}
              <FetchNote job={wt.fetch} who={priv ? "them" : "them and their ancestors"} />
            </div>
          )}

          <div className="person-actions">
            <Link className="button" href={`/person/${w}/tree`}>Pedigree</Link>
            <Link className="button secondary" href={`/relationships?a=${encodeURIComponent(w)}`}>Relationships</Link>
            {mine && (
              <Link className="button secondary" href={`/person/${w}/reconstruction`}>
                Reconstructed DNA · {mine.cm} cM
              </Link>
            )}
            <span className="rule" aria-hidden="true" />
            <span className="quiet-group">
              <Link className="button quiet" href={`/person/${w}/edit`}>Edit details</Link>
              <Link className="button quiet" href={`/person/new?${childRole}=${w}`}>Add child</Link>
              <Link className="button quiet" href={`/dna/new?wikitree_id=${encodeURIComponent(w)}`}>Add DNA kit</Link>
              <Link className="button quiet" href={priv ? `/merge?duplicate=${encodeURIComponent(w)}` : `/merge?survivor=${encodeURIComponent(w)}`}>
                {priv ? "Merge into…" : "Merge a duplicate in…"}
              </Link>
            </span>
          </div>
        </section>

        {(kits.length > 0 || p.haplogroups || p.tags) && (
          <MinCmProvider>
            <section className="dna-section" aria-labelledby="dna-heading">
              <div className="dna-head">
                <h2 id="dna-heading">DNA</h2>
                {matched && <MinCmInput />}
              </div>

              <div className="panel kits-card">
                {kits.length > 0 && (
                  <div className="kits-row">
                    {kits.map((k) => (
                      <Link key={kitRef(k)} href={`/dna/kit/${kitRef(k)}`} className="kit-tile">
                        <span className="site">{siteLabel(k.site)}</span>
                        <span className="id">{kitRef(k)}</span>
                      </Link>
                    ))}
                    <span className="spacer" />
                    {matched && <Link className="paint-link" href={`/dna/paint?base=${encodeURIComponent(w)}`}>Paint on the chromosomes →</Link>}
                  </div>
                )}
                {(p.tags || p.haplogroups) && (
                  <dl className="dna-facts">
                    {p.tags && <><dt>Tags</dt><dd>{list(p.tags).map((t) => <Link key={t} className="tag" href={`/dna?tag=${encodeURIComponent(t)}`}>{t}</Link>)}</dd></>}
                    {p.haplogroups && <><dt>Haplogroups</dt><dd>{list(p.haplogroups).join(", ")}</dd></>}
                  </dl>
                )}
                {kits.filter((k) => k.notes).map((k) => (
                  <div key={kitRef(k)} className="kit-note">
                    <div className="small">
                      <Link href={`/dna/kit/${kitRef(k)}`}>Kit {kitRef(k)}</Link>
                      <span className="muted"> · {siteLabel(k.site)}</span>
                    </div>
                    <p className="notes">{k.notes}</p>
                  </div>
                ))}
              </div>

              {matched && (
                <div className="tools">
                  <div className="panel tool-card">
                    <h3>Reconstruct ancestors</h3>
                    <p className="summary">
                      Walks this tester&apos;s shared segments up their tree, as far as the
                      evidence reaches, and records which ancestor each one came down through.
                    </p>
                    <details className="how">
                      <summary>How this works</summary>
                      <p>
                        A step is taken only while every line a match shares with them leads the
                        same way, so endogamy cannot put a segment on the wrong line. Run it again
                        after importing new matches.
                      </p>
                    </details>
                    <ActionForm action={reconstructAncestors} submit="Reconstruct ancestors"
                      className="tool-form"
                      busy="Walking this tester’s segments up the tree…"
                      busyLabel="Reconstructing…"
                      extra={<>
                        <Link href={`/person/${w}/sides`}>Chromosomes by side</Link>
                        <Link href={`/person/${w}/side-evidence`}>What put a segment on a copy</Link>
                        <Link href={`/person/${w}/reconstruction-gaps`}>Comparisons that would decide more</Link>
                      </>}>
                      <input type="hidden" name="wikitree_id" value={w} />
                      <MinCmField />
                    </ActionForm>
                  </div>
                </div>
              )}
            </section>
          </MinCmProvider>
        )}

        {p.notes && (
          <section className="panel notes-card">
            <h2>Notes</h2>
            <p className="notes">{p.notes}</p>
          </section>
        )}

        <details className="edit-box" key={p.notes}>
          <summary>{p.notes ? "Edit notes" : "Add notes"}</summary>
          <ActionForm action={saveNotes} submit="Save notes">
            <input type="hidden" name="id" value={w} />
            <label className="inline">Notes<textarea name="notes" rows={5} defaultValue={p.notes} /></label>
            <p className="help">Private: kept only in this database{!priv && ", never on WikiTree"}. Leave it empty to remove them.</p>
          </ActionForm>
        </details>

        <details className="edit-box">
          <summary>Edit tags</summary>
          <ActionForm action={tagPerson} submit="Save tags">
            <input type="hidden" name="id" value={w} />
            <input type="hidden" name="old_tags" value={p.tags ?? ""} />
            <TagPicker name="tags" defaultValue={p.tags ?? ""} available={available} />
          </ActionForm>
        </details>
      </div>

      <aside className="person-side">
        <section className="panel">
          <h2 className="label-heading">Parents</h2>
          <ul>
            <li>{p.father ? parentLink(p.father) : addParent("father")}</li>
            <li>{p.mother ? parentLink(p.mother) : addParent("mother")}</li>
          </ul>
          {wt?.on && !fetching && (wt.father_on_wikitree || wt.mother_on_wikitree) && (
            <ActionForm action={fetchPerson} submit="Look for them again" busyLabel="Asking…">
              <input type="hidden" name="id" value={w} />
            </ActionForm>
          )}
        </section>

        <section className="panel">
          <h2 className="label-heading">Spouses &amp; children</h2>
          {spouses.length === 0 && !byOther.has("") && (
            <p className="empty">None recorded. <Link href={`/person/new?${childRole}=${w}`}>Add</Link></p>
          )}
          {spouses.map((s) => {
            const m = marriages.find((x) => x.spouse === s);
            return (
              <div key={s} className="family">
                <PersonLink p={known.get(s)} id={s} />
                {m && (m.date || m.place) && <div className="muted small">m. {[formatDate(m.date), m.place].filter(Boolean).join(", ")}</div>}
                <ChildList kids={byOther.get(s) ?? []} />
              </div>
            );
          })}
          {byOther.has("") && (
            <div className="family">
              <span className="muted">Other parent unknown</span>
              <ChildList kids={byOther.get("") ?? []} />
            </div>
          )}
        </section>

        {siblings.length > 0 && (
          <section className="panel">
            <h2 className="label-heading">Siblings</h2>
            <ul>
              {siblings.map((s) => known.get(s) ?? ({ wikitree_id: s } as Summary))
                .sort((a, b) => (a.birth_date || "9999").localeCompare(b.birth_date || "9999"))
                .map((s) => (
                  <li key={s.wikitree_id}>
                    <PersonLink p={known.get(s.wikitree_id)} id={s.wikitree_id} />
                    {(s.father !== p.father || s.mother !== p.mother) && known.has(s.wikitree_id) &&
                      <span className="muted small"> (half)</span>}
                  </li>
                ))}
            </ul>
          </section>
        )}

        {wtCategories.length > 0 && (
          <section className="panel">
            <h2 className="label-heading">WikiTree categories</h2>
            {wtCategories.map((c) => (
              <Link key={c} href={`/category/${encodeURIComponent(c)}`} className="tag">{c.replace(/_/g, " ")}</Link>
            ))}
          </section>
        )}
      </aside>
    </div>
  );
}

function ChildList({ kids }: { kids: Summary[] }) {
  if (!kids.length) return null;
  return (
    <ul className="children">
      {kids.map((c) => <li key={c.wikitree_id}><PersonLink p={c.given_names !== undefined ? c : undefined} id={c.wikitree_id} /></li>)}
    </ul>
  );
}
