import type { Metadata } from "next";
import ActionForm from "@/components/ActionForm";
import FetchNote from "@/components/FetchNote";
import PersonLink from "@/components/PersonLink";
import { api, getPeople, type WikiTreeStatus } from "@/lib/api";
import { formatMoment } from "@/lib/dates";
import { refreshAll } from "./actions";

export const metadata: Metadata = { title: "WikiTree" };

export default async function WikiTree() {
  const s = await api<WikiTreeStatus>("/wikitree");
  const people = await getPeople(s.fetches.map((f) => f.wikitree_id ?? ""));
  const busy = s.refresh?.state === "queued" || s.refresh?.state === "running";

  return (
    <>
      <h1>WikiTree</h1>
      <p>
        When you add someone who has died by their WikiTree ID, they and all their ancestors
        there are copied here in the background, which can take several minutes for a long
        pedigree. Everyone copied is refreshed once a day, or
        when you next open this if a day was missed. Make changes about them on WikiTree.
      </p>

      <section className="panel">
        <dl className="stats">
          <div className="stat"><dt>People from WikiTree</dt><dd>{s.people.toLocaleString()}</dd></div>
          <div className="stat"><dt>Last refreshed</dt>
            <dd>{formatMoment(s.refreshed_at) || <span className="muted">not yet</span>}</dd></div>
          {s.on && !busy && s.next_refresh && (
            <div className="stat"><dt>Next refresh</dt><dd>{formatMoment(s.next_refresh)}</dd></div>
          )}
        </dl>
        <FetchNote job={s.refresh} who="everyone" />
        {s.refresh?.state === "done" && (
          <p className="help">
            The last refresh changed {s.refresh.changed.toLocaleString()} and added {s.refresh.added.toLocaleString()}.
          </p>
        )}
        {s.on
          ? <ActionForm action={refreshAll} submit={s.refresh?.state === "running" ? null : "Refresh everyone now"} busyLabel="Asking…"><></></ActionForm>
          : <p className="help">Fetching from WikiTree is turned off (DNA_API_WIKITREE_URL is empty).</p>}
      </section>

      {s.fetches.length > 0 && (
        <>
          <h2>Ancestors still being fetched ({s.fetches.length})</h2>
          <ul>
            {s.fetches.map((f) => (
              <li key={f.wikitree_id}>
                <PersonLink p={people.get(f.wikitree_id!)} id={f.wikitree_id!} />
                <FetchNote job={f} who="them and their ancestors" />
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
