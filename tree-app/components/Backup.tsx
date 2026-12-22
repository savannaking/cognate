"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { BackupCounts } from "@/lib/api";
import { formatMoment } from "@/lib/dates";

type Problem = { title: string; detail: string };

/** POST to one of app/api/backup's routes; throws a Problem. */
async function post<T>(path: string, body?: File): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/backup/${path}`, { method: "POST", body });
  } catch {
    // The browser can't read a file that has changed or gone since it was chosen either.
    throw { title: "That didn\u2019t work", detail: "The file couldn\u2019t be read, or cognate didn\u2019t answer. Choose the file again." };
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw { title: data?.title ?? "That didn\u2019t work", detail: data?.detail ?? `cognate answered ${res.status}.` };
  return data as T;
}

const Trouble = ({ problem }: { problem: Problem | null }) => problem && (
  <div className="problem" role="alert"><strong>{problem.title}</strong><div>{problem.detail}</div></div>
);
const Busy = ({ children }: { children: React.ReactNode }) => (
  <div className="busy" role="status"><span className="spinner" aria-hidden="true" /><span>{children}</span></div>
);

export function SaveBackup() {
  const router = useRouter();
  useEffect(() => {
    // from the desktop app, once the file is where the person wanted it
    const saved = () => router.refresh();
    window.addEventListener("cognate-backup-saved", saved);
    return () => window.removeEventListener("cognate-backup-saved", saved);
  }, [router]);
  return <p><a className="button" href="/api/backup/file" download>Save a backup</a></p>;
}

const ROWS: [keyof BackupCounts, string][] = [
  ["private_people", "People you entered"], ["wikitree_people", "People from WikiTree"],
  ["kits", "DNA tests"], ["matches", "Matches"], ["segments", "Shared segments"]];

/** Choose a file, see what is in it beside what is here, and only then replace. */
export function Restore({ here, empty }: { here: BackupCounts; empty: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [found, setFound] = useState<{ made_at: string; counts: BackupCounts } | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState<"check" | "restore" | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);

  async function choose(f: File | null) {
    setFile(f); setFound(null); setTyped(""); setProblem(null);
    if (!f) return;
    setBusy("check");
    try { setFound(await post("check", f)); } catch (e) { setProblem(e as Problem); }
    setBusy(null);
  }

  async function restore(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !sure) return;
    setBusy("restore"); setProblem(null);
    try {
      await post(`restore?replace=${!empty}`, file);
      window.location.assign("/backup?restored=1");      // every page loaded before is out of date
    } catch (err) { setProblem(err as Problem); setBusy(null); }
  }

  const sure = empty || typed.trim().toLowerCase() === "replace";
  return (
    <form className="upload" onSubmit={restore}>
      <label>Backup file (cognate-backup-….zip)
        <input type="file" accept=".zip,application/zip" disabled={busy !== null}
          onChange={(e) => choose(e.target.files?.[0] ?? null)} />
      </label>
      <Trouble problem={problem} />
      {busy === "check" && <Busy>Checking the file…</Busy>}
      {found && (
        <>
          <table className="results narrow">
            <thead><tr><th /><th>In the backup</th>{!empty && <th>In cognate now</th>}</tr></thead>
            <tbody>
              <tr><td>Saved</td><td>{formatMoment(found.made_at)}</td>{!empty && <td />}</tr>
              {ROWS.map(([k, label]) => (
                <tr key={k}><td>{label}</td><td>{found.counts[k].toLocaleString()}</td>
                  {!empty && <td>{here[k].toLocaleString()}</td>}</tr>
              ))}
            </tbody>
          </table>
          {!empty && (
            <label>Everything in cognate now will be replaced. Type &quot;replace&quot; to go ahead
              <input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" disabled={busy !== null} />
            </label>
          )}
          {busy === "restore" ? <Busy>Restoring. Leave cognate open until it is done…</Busy> : (
            <div className="actions"><button type="submit" disabled={!sure}>{empty ? "Restore this backup" : "Replace my tree with this backup"}</button></div>
          )}
        </>
      )}
    </form>
  );
}

export function SwitchBack() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  async function go() {
    setBusy(true); setProblem(null);
    try {
      await post("switch-back");
      window.location.assign("/backup?restored=back");
    } catch (e) { setProblem(e as Problem); setBusy(false); }
  }
  return (
    <>
      <Trouble problem={problem} />
      {busy ? <Busy>Switching back…</Busy>
        : <button type="button" className="secondary" onClick={go}>Switch back to it</button>}
    </>
  );
}
