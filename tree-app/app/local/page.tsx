import type { Metadata } from "next";
import PersonLink from "@/components/PersonLink";
import { api, getPeople, isPlaceholder, yes } from "@/lib/api";
import { formatMoment } from "@/lib/dates";

export const metadata: Metadata = { title: "Local changes" };

interface Override { wikitree_id: string; father: string; mother: string; status: string; updated: string; note: string }
interface Merge { merge_id: string; merged_at: string; duplicate: string; survivor: string; summary: string }
interface Private { wikitree_id: string; placeholder: string; is_living: string; ged_ids: string; father: string; mother: string }

export default async function LocalChanges() {
  const [overrides, priv, merges] = await Promise.all([
    api<Override[]>("/tree-overrides"),
    api<Private[]>("/tree-private"),
    api<Merge[]>("/merges").catch(() => [] as Merge[]),
  ]);
  const ids = [...overrides.flatMap((o) => [o.wikitree_id, o.father, o.mother]),
  ...priv.map((p) => p.wikitree_id), ...merges.map((m) => m.survivor)];
  const people = await getPeople(ids.filter(Boolean));
  const waiting = priv.filter((p) => !yes(p.is_living) && !isPlaceholder(p.wikitree_id));
  const madeUp = priv.filter((p) => isPlaceholder(p.wikitree_id));
  const living = priv.filter((p) => yes(p.is_living) && !isPlaceholder(p.wikitree_id));

  return (
    <>
      <h1>Local changes</h1>
      <p className="muted">
        What this tree has beyond the WikiTree data: parent links and people entered here.
      </p>

      <h2>Parent links not in the WikiTree data yet ({overrides.length})</h2>
      {overrides.length === 0 ? <p className="muted small">None.</p> : (
        <Table head={["Person", "Father", "Mother", "Status", "Changed", "Note"]} rows={overrides.map((o) => [
          <PersonLink key="p" p={people.get(o.wikitree_id)} id={o.wikitree_id} />,
          o.father ? <PersonLink key="f" p={people.get(o.father)} id={o.father} /> : <span className="muted">from WikiTree</span>,
          o.mother ? <PersonLink key="m" p={people.get(o.mother)} id={o.mother} /> : <span className="muted">from WikiTree</span>,
          o.status, o.updated, o.note])} />
      )}

      <h2>People who have died, waiting for their WikiTree profile ({waiting.length})</h2>
      <PeopleList list={waiting} people={people} />
      <h2>Private people ({madeUp.length})</h2>
      <p className="help">Not on WikiTree; give them their real ID from their page once they have one.</p>
      <PeopleList list={madeUp} people={people} />
      <h2>Living people ({living.length})</h2>
      <PeopleList list={living} people={people} />

      <h2>Merged profiles ({merges.length})</h2>
      <p className="help"><a href="/merge">Merge two profiles</a> that are one person.</p>
      {merges.length > 0 && (
        <Table head={["Merged", "Duplicate", "Into", "What moved"]} rows={merges.map((m) => [
          formatMoment(m.merged_at), m.duplicate,
          <PersonLink key="s" p={people.get(m.survivor)} id={m.survivor} />, m.summary.replace(/_/g, " ")])} />
      )}
    </>
  );
}

function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="table-wrap">
      <table className="results">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function PeopleList({ list, people }: { list: Private[]; people: Map<string, import("@/lib/api").Summary> }) {
  if (!list.length) return <p className="muted small">None.</p>;
  return (
    <ul className="columns">
      {list.map((p) => (
        <li key={p.wikitree_id}>
          <PersonLink p={people.get(p.wikitree_id)} id={p.wikitree_id} />
          {p.ged_ids && <span className="kit-badge" title={`Kits: ${p.ged_ids}`}>DNA</span>}
        </li>
      ))}
    </ul>
  );
}
