// The few things read straight from the WikiTree tables, because only they have them (marriages
// and WikiTree's categories). Everything else about people comes from dna-api.

import { getPeople } from "./api";
import { lifespan } from "./dates";
import { sql } from "./db";

import { withSuffix } from "./name";

/** Given names, then surname(s): "(Birth) Current" when they differ, then any suffix (Jr). */
export function displayName(p: { given_names?: string | null; last_name_birth?: string | null;
  last_name_current?: string | null; suffix?: string | null }) {
  const last =
    p.last_name_current && p.last_name_birth && p.last_name_current !== p.last_name_birth
      ? `(${p.last_name_birth}) ${p.last_name_current}`
      : p.last_name_birth || p.last_name_current || "";
  return withSuffix([p.given_names, last].filter(Boolean).join(" "), p.suffix) || "(no name)";
}

export interface Marriage {
  spouse: string; // WikiTree ID
  date: string | null;
  place: string | null;
}

/** Marriages the WikiTree data records for a person in it (none for private people). */
export async function getMarriages(wikitreeId: string): Promise<Marriage[]> {
  return sql<Marriage[]>`
    SELECT s.wikitree_id AS spouse,
           CASE m.date_precision WHEN 'year' THEN to_char(m.marriage_date, 'FMYYYY')
                WHEN 'month' THEN to_char(m.marriage_date, 'FMYYYY-MM')
                ELSE m.marriage_date::text END AS date,
           m.place
    FROM person p
    JOIN marriage m ON p.id IN (m.person_a, m.person_b)
    JOIN person s ON s.id = CASE WHEN m.person_a = p.id THEN m.person_b ELSE m.person_a END
    WHERE p.wikitree_id = ${wikitreeId}
    ORDER BY m.marriage_date NULLS LAST, m.id`;
}

/** WikiTree categories of a person in the WikiTree data. */
export async function getCategories(wikitreeId: string): Promise<string[]> {
  const rows = await sql<{ slug: string }[]>`
    SELECT c.slug FROM person p
    JOIN person_category pc ON pc.person_id = p.id
    JOIN category c ON c.id = pc.category_id
    WHERE p.wikitree_id = ${wikitreeId} ORDER BY c.slug`;
  return rows.map((r) => r.slug);
}

/** IDs of the people in a WikiTree category (the first `limit`), and how many there are. */
export async function getCategoryMembers(slug: string, limit = 500) {
  const cat = await sql<{ id: number }[]>`SELECT id FROM category WHERE slug = ${slug}`;
  if (!cat[0]) return null;
  const [members, total] = await Promise.all([
    sql<{ wikitree_id: string }[]>`
      SELECT p.wikitree_id
      FROM person_category pc JOIN person p ON p.id = pc.person_id
      WHERE pc.category_id = ${cat[0].id}
      ORDER BY p.last_name_birth, p.birth_date NULLS LAST LIMIT ${limit}`,
    sql<{ n: number }[]>`SELECT count(*)::int AS n FROM person_category WHERE category_id = ${cat[0].id}`,
  ]);
  return { ids: members.map((m) => m.wikitree_id), total: total[0].n };
}

/** How many people the tree holds, for the home page. The WikiTree side can run to millions of
 *  rows, so it is Postgres's own estimate unless the table is small. */
export async function peopleCount() {
  const [r] = await sql<{ est: number; private: number }[]>`
    SELECT greatest(c.reltuples, 0)::float8 AS est,
           (SELECT count(*)::int FROM tree_private) AS private
    FROM pg_class c WHERE c.oid = 'wikitree.person'::regclass`;
  if (r.est > 100_000) return { wikitree: Math.round(r.est), private: r.private };
  const [n] = await sql<{ n: number }[]>`SELECT count(*)::int AS n FROM person`;
  return { wikitree: n.n, private: r.private };
}

/** Someone's parents by ID, named for a form (ParentChoice). */
export async function currentParents(father?: string, mother?: string) {
  const known = await getPeople([father, mother].filter((x): x is string => !!x));
  const named = (id?: string) => {
    if (!id) return null;
    const p = known.get(id);
    return { id, name: p ? `${displayName(p)} ${lifespan(p.birth_date, p.death_date)}`.trim() : id };
  };
  return { father: named(father), mother: named(mother) };
}
