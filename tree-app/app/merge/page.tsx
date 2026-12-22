import type { Metadata } from "next";
import Link from "next/link";
import ActionForm from "@/components/ActionForm";
import ApiProblem from "@/components/ApiProblem";
import PersonLink from "@/components/PersonLink";
import PersonPicker from "@/components/PersonPicker";
import { api, ApiError, getPeople, type Summary } from "@/lib/api";
import { formatMoment } from "@/lib/dates";
import { mergePeople } from "./actions";

export const metadata: Metadata = { title: "Merge profiles" };

type Search = Promise<{ duplicate?: string; survivor?: string; merged?: string }>;

interface Kit { kit: string; site: string; managed: boolean }
interface Side {
  wikitree_id: string; private: boolean; placeholder: boolean; name: string;
  fields: Record<string, string>;
  kits: Kit[]; tags: string[];
  children: string[];
  reconstruction: { built_at: string; segments: number } | null;
  documented_ties: number;
}
interface Field {
  field: string; label: string; duplicate: string; survivor: string;
  status: "same" | "keep" | "fill" | "conflict"; editable: boolean; default: string; needs_choice: boolean;
}
interface Preview {
  duplicate: Side; survivor: Side; fields: Field[];
  warnings: string[]; blocked: string; needs_choice: string[];
}
interface MergeRow { merge_id: string; merged_at: string; duplicate: string; survivor: string; summary: string }

const PARENT = new Set(["father", "mother"]);

export default async function Merge({ searchParams }: { searchParams: Search }) {
  const q = await searchParams;
  const duplicate = (q.duplicate ?? "").trim();
  const survivor = (q.survivor ?? "").trim();

  if (q.merged) return <Done id={q.merged} survivor={survivor} />;

  let pv: Preview | null = null;
  let error: ApiError | null = null;
  if (duplicate && survivor) {
    try {
      pv = await api<Preview>("/merge/preview", { query: { duplicate, survivor } });
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      error = e;
    }
  }
  const people = pv
    ? await getPeople([pv.duplicate.wikitree_id, pv.survivor.wikitree_id,
      ...pv.duplicate.children, ...pv.survivor.children,
      ...pv.fields.filter((f) => PARENT.has(f.field)).flatMap((f) => [f.duplicate, f.survivor])])
    : new Map<string, Summary>();

  return (
    <>
      <h1>Merge profiles</h1>
      <p className="muted">
        For one person entered twice: a private profile (usually a placeholder) merged into the
        one that stays, which can be private or on WikiTree. Two WikiTree profiles are merged on
        WikiTree.
      </p>

      <form action="/merge" className="merge-pick">
        <PersonPicker name="duplicate" label="Profile to remove (must be private)" defaultValue={duplicate} />
        <PersonPicker name="survivor" label="Profile that stays (private or WikiTree)" defaultValue={survivor} />
        <div className="actions"><button type="submit">Compare</button></div>
      </form>

      {error && <ApiProblem error={error} />}
      {pv && <Comparison pv={pv} people={people} />}
    </>
  );
}

function Comparison({ pv, people }: { pv: Preview; people: Map<string, Summary> }) {
  const d = pv.duplicate, s = pv.survivor;
  const who = (id: string) => (id ? <PersonLink p={people.get(id)} id={id} /> : <span className="muted">none</span>);
  const val = (f: Field, v: string) =>
    PARENT.has(f.field) ? who(v) : v ? <span className={f.field === "notes" ? "notes" : ""}>{v}</span> : <span className="muted">blank</span>;
  const swap = `/merge?duplicate=${encodeURIComponent(s.wikitree_id)}&survivor=${encodeURIComponent(d.wikitree_id)}`;
  const moves = `${d.wikitree_id}'s go to ${s.wikitree_id}`;

  return (
    <>
      <p className="small">
        <strong>{d.wikitree_id}</strong> will be removed and <strong>{s.wikitree_id}</strong> stays. <Link href={swap}>Swap them</Link>
        {!s.private && <> · {s.wikitree_id} is on WikiTree, so its name, sex and dates stay as WikiTree has them.</>}
      </p>
      {pv.blocked && <ApiProblem error={{ title: "Can't merge these two", message: pv.blocked }} />}

      <ActionForm action={mergePeople} submit={pv.blocked ? null : `Merge ${d.wikitree_id} into ${s.wikitree_id}`}
        busy="Merging…" busyLabel="Merging…">
        <input type="hidden" name="duplicate" value={d.wikitree_id} />
        <input type="hidden" name="survivor" value={s.wikitree_id} />

        <div className="table-wrap">
          <table className="results merge-table">
            <thead>
              <tr>
                <th />
                <th>{d.wikitree_id} (will be removed)<div className="small">{who(d.wikitree_id)} <span className="muted">· {d.private ? "private" : "WikiTree"}</span></div></th>
                <th>{s.wikitree_id} (stays)<div className="small">{who(s.wikitree_id)} <span className="muted">· {s.private ? "private" : "WikiTree"}</span></div></th>
                <th>Use the value from</th>
              </tr>
            </thead>
            <tbody>
              {pv.fields.map((f) => (
                <tr key={f.field} className={f.status === "conflict" ? "merge-conflict" : undefined}>
                  <th scope="row">{f.label}</th>
                  <td>{val(f, f.duplicate)}</td>
                  <td>{val(f, f.survivor)}</td>
                  <td><Choice f={f} from={d.wikitree_id} to={s.wikitree_id} /></td>
                </tr>
              ))}
              <Row label="Kits" a={d.kits.map(kit)} b={s.kits.map(kit)} note={moves} />
              <Row label="Tags" a={d.tags.map(tag)} b={s.tags.map(tag)} note={`both sets go on ${s.wikitree_id}`} />
              <Row label="Children" a={d.children.map((c) => <span key={c}>{who(c)} </span>)}
                b={s.children.map((c) => <span key={c}>{who(c)} </span>)} note={moves} />
              <Row label="Reconstruction" a={rec(d)} b={rec(s)} note={d.reconstruction && s.reconstruction ? `${s.wikitree_id}'s is used` : d.reconstruction ? moves : ""} />
              <Row label="Documented ties" a={count(d.documented_ties)} b={count(s.documented_ties)} note={d.documented_ties ? `changed to ${s.wikitree_id}` : ""} />
            </tbody>
          </table>
        </div>

        {pv.warnings.length > 0 && (
          <div className="note">
            <strong>Before merging</strong>
            <ul>{pv.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          </div>
        )}
        {!pv.blocked && (
          <p className="help">
            Every row the merge changes or deletes is kept as it was, in the merge record
            (dna.person_merges), so it can be put back by hand.
          </p>
        )}
      </ActionForm>
    </>
  );
}

/** The radios for one field. Only a real disagreement must be chosen; a value only the
 *  profile being removed (`from`) has is taken unless the one that stays (`to`) is picked. */
function Choice({ f, from, to }: { f: Field; from: string; to: string }) {
  if (f.status === "same") return <span className="muted small">the same</span>;
  if (f.status === "keep") return <span className="muted small">{to}</span>;
  if (!f.editable) return <span className="muted small">{to} (WikiTree&apos;s own)</span>;
  const name = `f:${f.field}`;
  const def = f.default;
  return (
    <span className="merge-choice">
      <label><input type="radio" name={name} value="duplicate" defaultChecked={def === "duplicate"} required={f.needs_choice} /> {from}</label>
      <label><input type="radio" name={name} value="survivor" defaultChecked={def === "survivor"} /> {to}{!f.survivor && " (blank)"}</label>
      {f.field === "notes" && f.status === "conflict" &&
        <label><input type="radio" name={name} value="both" defaultChecked={def === "both"} /> both</label>}
    </span>
  );
}

function Row({ label, a, b, note }: { label: string; a: React.ReactNode; b: React.ReactNode; note: string }) {
  const empty = (x: React.ReactNode) => (Array.isArray(x) ? x.length === 0 : !x);
  if (empty(a) && empty(b)) return null;
  return (
    <tr>
      <th scope="row">{label}</th>
      <td>{empty(a) ? <span className="muted">none</span> : a}</td>
      <td>{empty(b) ? <span className="muted">none</span> : b}</td>
      <td><span className="muted small">{note}</span></td>
    </tr>
  );
}

const kit = (k: Kit) => <span key={k.kit} className="tag">{k.kit} <span className="muted">{k.site || "no site"}</span></span>;
const tag = (t: string) => <span key={t} className="tag">{t}</span>;
const rec = (x: Side) => x.reconstruction && <>built {formatMoment(x.reconstruction.built_at)} · {x.reconstruction.segments} segments</>;
const count = (n: number) => (n ? String(n) : "");

async function Done({ id, survivor }: { id: string; survivor: string }) {
  const rows = await api<MergeRow[]>("/merges", { query: { wikitree_id: survivor } }).catch(() => []);
  const m = rows.find((r) => r.merge_id === id);
  const people = await getPeople([survivor]);
  return (
    <>
      <h1>Merged</h1>
      {m ? (
        <div className="ok" role="status">
          {m.duplicate} was merged into <PersonLink p={people.get(survivor)} id={survivor} /> at {formatMoment(m.merged_at)}.
          <div className="small muted">{m.summary.replace(/_/g, " ")}</div>
        </div>
      ) : <p>Merge {id} is done.</p>}
      <ul>
        <li>If {survivor} has a reconstruction, run it again from <Link href={`/person/${encodeURIComponent(survivor)}`}>their profile</Link>: the tree changed.</li>
        <li>The rows the merge changed are kept in dna.person_merges (merge {id}).</li>
      </ul>
      <p><Link href="/merge">Merge another pair</Link></p>
    </>
  );
}
