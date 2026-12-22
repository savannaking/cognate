import type { FetchJob } from "@/lib/api";
import { formatTime } from "@/lib/dates";

/** How a fetch from WikiTree stands, in a sentence; nothing for one that finished well. The page
 *  doesn't wait for it: this is how it stood when the page was opened. */
export default function FetchNote({ job, who }: { job: FetchJob | null; who: string }) {
  if (!job || job.state === "done") return null;
  if (job.state === "running") {
    return <p className="help" role="status">Getting {who} from WikiTree, started at {formatTime(job.started_at)}
      {job.total && job.done < job.total
        ? ` (${job.done.toLocaleString()} of ${job.total.toLocaleString()} so far)`
        : job.done ? ` (${job.done.toLocaleString()} so far)` : ""}. Reload to see how it went.</p>;
  }
  if (job.state === "queued") {
    return <p className="help" role="status">{job.message
      ? <>{job.message} Trying again after {formatTime(job.not_before)}.</>
      : <>Waiting to get {who} from WikiTree, asked at {formatTime(job.requested_at)}. Reload in a moment.</>}</p>;
  }
  return <p className="help" role="status">Couldn&apos;t get {who} from WikiTree at {formatTime(job.finished_at)}. {job.message}</p>;
}
