import Link from "next/link";
import { redirect } from "next/navigation";
import ActionForm from "@/components/ActionForm";
import ApiProblem from "@/components/ApiProblem";
import FetchNote from "@/components/FetchNote";
import PersonLink from "@/components/PersonLink";
import { api, ApiError, searchPeople, WIKITREE_ID, type BackupStatus, type Summary, type WikiTreeStatus } from "@/lib/api";
import { formatDate, formatTime } from "@/lib/dates";
import { peopleCount } from "@/lib/people";
import { refreshAll } from "./wikitree/actions";

type SP = Promise<Record<string, string | undefined>>;

const LIMIT = 200;

export default async function Home({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const surname = sp.surname?.trim() ?? "";

  // A WikiTree ID goes straight to the profile.
  if (WIKITREE_ID.test(surname)) redirect(`/person/${encodeURIComponent(surname)}`);

  let results: Summary[] | null = null;
  let error: ApiError | null = null;
  if (surname) {
    try {
      results = await searchPeople({
        surname, given: sp.given, place: sp.place, limit: LIMIT,
        born_from: Number(sp.from) || undefined, born_to: Number(sp.to) || undefined,
      });
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      error = e;
    }
  }
  const count = results || error ? null : await peopleCount();

  const wt = count?.wikitree ? await api<WikiTreeStatus>("/wikitree").catch(() => null) : null;
  const refreshing = wt?.refresh?.state === "queued" || wt?.refresh?.state === "running";

  const backup = count ? await api<BackupStatus>("/backup").catch(() => null) : null;

  const empty = count !== null && count.wikitree + count.private === 0;

  return (
    <>
      {empty && (
        <section className="panel welcome">
          <h1>Start with yourself</h1>
          <p>Add yourself first, then your parents, and work back from there. Living people stay
            private, on this computer.</p>
          <p className="welcome-choices">
            <Link className="button" href="/person/new?self=1">Add yourself</Link>
            <a className="button secondary" href="/wikitree/sign-in">Sign in with WikiTree</a>
          </p>
          <p className="help">On WikiTree already? Sign in, and your ancestors come from there, with the
            living relatives whose profiles you can see.</p>
          <p className="help">Used cognate before? <Link href="/backup#restore">Restore a backup</Link></p>
        </section>
      )}
      {empty ? <h2>Search</h2> : <h1>Search</h1>}
      <form className="search-form" action="/">
        <label>Surname (end with * for prefix)
          <input name="surname" defaultValue={surname} required />
        </label>
        <label>Given name
          <input name="given" defaultValue={sp.given ?? ""} />
        </label>
        <label>Born from
          <input name="from" type="number" defaultValue={sp.from ?? ""} />
        </label>
        <label>Born to
          <input name="to" type="number" defaultValue={sp.to ?? ""} />
        </label>
        <label>Place contains
          <input name="place" defaultValue={sp.place ?? ""} />
        </label>
        <button type="submit">Search</button>
      </form>

      {count && !empty && (
        <p className="muted small">
          {`${count.wikitree.toLocaleString()} people from WikiTree and ${count.private.toLocaleString()} private.`}
          {" "}<Link href="/changes">Recent changes</Link>
        </p>
      )}
      {backup && !empty && (
        <p className="muted small">
          {backup.saved_at ? `Last backup saved ${formatTime(backup.saved_at)}.` : "You haven\u2019t saved a backup yet."}
          {" "}<Link href="/backup">Save a backup</Link>
        </p>
      )}
      {wt?.on && (
        <div className="wikitree-line">
          <span className="muted small">
            {wt.refreshed_at ? `Last refreshed from WikiTree ${formatTime(wt.refreshed_at)}` : "Not refreshed from WikiTree yet"}
          </span>
          {!refreshing && (
            <ActionForm action={refreshAll} submit="Refresh from WikiTree" busyLabel="Asking…"><></></ActionForm>
          )}
          <FetchNote job={wt.refresh} who="everyone" />
        </div>
      )}
      {error && <ApiProblem error={error} />}

      {results && (
        <>
          <p className="muted small">
            {results.length === LIMIT ? `First ${LIMIT} matches` : `${results.length} match${results.length === 1 ? "" : "es"}`},
            {surname.endsWith("*") ? " by surname, then birth date." : " by birth date."}
          </p>
          <div className="table-wrap">
            <table className="results">
              <thead>
                <tr><th>Name</th><th>Born</th><th>Birthplace</th><th>Died</th><th>ID</th></tr>
              </thead>
              <tbody>
                {results.map((p) => (
                  <tr key={p.wikitree_id}>
                    <td><PersonLink p={p} showDates={false} />{p.ged_ids && <span className="kit-badge" title={`Kits: ${p.ged_ids}`}>DNA</span>}</td>
                    <td>{formatDate(p.birth_date)}</td>
                    <td>{p.birth_place}</td>
                    <td>{formatDate(p.death_date)}</td>
                    <td className="muted small">{p.wikitree_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
