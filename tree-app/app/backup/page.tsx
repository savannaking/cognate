import type { Metadata } from "next";
import { Restore, SaveBackup, SwitchBack } from "@/components/Backup";
import { api, type BackupStatus } from "@/lib/api";
import { formatMoment } from "@/lib/dates";

export const metadata: Metadata = { title: "Backup" };

export default async function Backup({ searchParams }: { searchParams: Promise<{ restored?: string }> }) {
  const { restored } = await searchParams;
  const s = await api<BackupStatus>("/backup");
  const empty = !Object.values(s.here).some(Boolean);

  return (
    <>
      <h1>Backup</h1>
      {restored && <div className="ok" role="status">
        {restored === "back" ? "The tree you had before is back." : "Your backup has been restored."}</div>}

      <section className="panel backup">
        <h2>Save a backup</h2>
        <p>
          One file with everything in cognate: the people you entered, DNA tests, matches, segments, notes,
          and the people copied from WikiTree. Keep it somewhere other than this computer, like a USB
          stick or your own cloud storage.
        </p>
        <div className="note">
          <strong>Keep this file private.</strong> It isn&apos;t encrypted, so anyone who can open it can read
          living people&apos;s names and details and their DNA matches. Anything you deleted in the last 90
          days is still in it, because it can still be undone.
        </div>
        {empty ? <p className="muted">There is nothing to back up yet.</p> : <SaveBackup />}
        <p className="help">{s.saved_at ? `Last saved ${formatMoment(s.saved_at)}.` : !empty && "You haven\u2019t saved a backup yet."}</p>
      </section>

      <section className="panel backup" id="restore">
        <h2>Restore a backup</h2>
        <p>
          {empty ? "Bring in a tree you saved before, for example on another computer."
            : "This replaces everything that is in cognate now. The two trees are not combined."}
          {" "}Backups from older versions of cognate work too.
        </p>
        <Restore here={s.here} empty={empty} />
      </section>

      {s.replaced && (
        <section className="panel backup">
          <h2>The tree you had before</h2>
          <p>
            Your last restore, {formatMoment(s.replaced.replaced_at)}, replaced a tree with{" "}
            {(s.replaced.counts.private_people + s.replaced.counts.wikitree_people).toLocaleString()} people
            and {s.replaced.counts.kits.toLocaleString()} DNA tests. It is kept on this computer until you
            restore again. Switching back keeps the tree you have now in its place.
          </p>
          <SwitchBack />
        </section>
      )}
    </>
  );
}
