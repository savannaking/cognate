import type { Metadata } from "next";
import ApiProblem from "@/components/ApiProblem";
import UndoForm from "@/components/UndoForm";
import { api, ApiError, type Change } from "@/lib/api";
import { formatTime } from "@/lib/dates";

export const metadata: Metadata = { title: "Recent changes" };

export default async function Changes() {
  let changes: Change[];
  try {
    changes = await api<Change[]>("/changes");
  } catch (e) {
    if (e instanceof ApiError) return <><h1>Recent changes</h1><ApiProblem error={e} /></>;
    throw e;
  }
  return (
    <>
      <h1>Recent changes</h1>
      <p className="muted">
        What you added, edited, merged or deleted in the last 90 days. Uploaded segments and what comes
        from WikiTree aren&apos;t listed.
      </p>
      {changes.length === 0 ? <p>Nothing yet.</p> : (
        <div className="table-wrap">
          <table className="results">
            <thead><tr><th>When</th><th>What</th><th /></tr></thead>
            <tbody>
              {changes.map((c) => (
                <tr key={c.change_id}>
                  <td className="muted" style={{ whiteSpace: "nowrap" }}>{formatTime(c.made_at)}</td>
                  <td>{c.label}{c.undone_at && <span className="muted"> (undone)</span>}</td>
                  <td><UndoForm change={c} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
