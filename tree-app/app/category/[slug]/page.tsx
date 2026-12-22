import type { Metadata } from "next";
import { notFound } from "next/navigation";
import PersonLink from "@/components/PersonLink";
import { getPeople } from "@/lib/api";
import { formatDate } from "@/lib/dates";
import { getCategoryMembers } from "@/lib/people";

type Params = Promise<{ slug: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  return { title: decodeURIComponent((await params).slug).replace(/_/g, " ") };
}

export default async function CategoryPage({ params }: { params: Params }) {
  const slug = decodeURIComponent((await params).slug);
  const data = await getCategoryMembers(slug);
  if (!data) notFound();
  const people = await getPeople(data.ids);

  return (
    <>
      <h1>{slug.replace(/_/g, " ")}</h1>
      <p className="muted small">
        {data.total.toLocaleString()} {data.total === 1 ? "person" : "people"}
        {data.total > data.ids.length && `, showing the first ${data.ids.length}`}
      </p>
      <div className="table-wrap">
        <table className="results">
          <thead><tr><th>Name</th><th>Born</th><th>Birthplace</th><th>Died</th></tr></thead>
          <tbody>
            {data.ids.map((w) => people.get(w)).filter((p) => p !== undefined).map((p) => (
              <tr key={p.wikitree_id}>
                <td><PersonLink p={p} showDates={false} /></td>
                <td>{formatDate(p.birth_date)}</td>
                <td>{p.birth_place}</td>
                <td>{formatDate(p.death_date)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
