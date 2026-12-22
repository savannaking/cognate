import Link from "next/link";
import { lifespan } from "@/lib/dates";
import { displayName } from "@/lib/people";

export interface LinkPerson {
  wikitree_id: string;
  given_names?: string;
  last_name_birth?: string;
  last_name_current?: string;
  suffix?: string;
  sex?: string;
  birth_date?: string;
  death_date?: string;
}

/** A person's name linking to their profile, with their years. An ID not found in the
 *  tree is shown as the bare ID. */
export default function PersonLink({ p, id, showDates = true }: { p?: LinkPerson; id?: string; showDates?: boolean }) {
  if (!p) {
    return id ? <Link href={`/person/${id}`} className="person-link U">{id}</Link> : null;
  }
  const span = showDates ? lifespan(p.birth_date, p.death_date) : "";
  return (
    <>
      <Link href={`/person/${p.wikitree_id}`} className={`person-link ${p.sex || "U"}`}>
        {displayName(p)}
      </Link>
      {!p.given_names && <span className="muted small"> {p.wikitree_id}</span>}
      {span && <span className="muted small"> {span}</span>}
    </>
  );
}
