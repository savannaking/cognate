// Dates come from dna-api as far as they are known: "1780", "1780-12" or "1780-12-01".

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatDate(d: string | null | undefined): string {
  if (!d) return "";
  const [y, m, day] = d.split("-");
  if (!m) return String(Number(y));
  if (!day) return `${MONTHS[Number(m) - 1]} ${Number(y)}`;
  return `${Number(day)} ${MONTHS[Number(m) - 1]} ${Number(y)}`;
}

export function yearOf(d: string | null | undefined): number | null {
  return d ? Number(d.slice(0, 4)) || null : null;
}

/** "1780–1860", "b. 1780", "d. 1860", or "". */
export function lifespan(birth: string | null | undefined, death: string | null | undefined): string {
  const b = yearOf(birth), dd = yearOf(death);
  if (b && dd) return `${b}–${dd}`;
  if (b) return `b. ${b}`;
  if (dd) return `d. ${dd}`;
  return "";
}

/** The same, without the day when it is today: "4:31 PM". */
export function formatTime(t: string | null | undefined): string {
  if (!t) return "";
  const at = new Date(t);
  return at.toDateString() === new Date().toDateString()
    ? at.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : formatMoment(t);
}

/** A timestamp from dna-api (a Postgres timestamptz) as a local date and time, for things
 *  that happened rather than things people did: "18 Dec 2026, 4:31 PM". Both the app and the
 *  database run on this machine, so local time is the right one. */
export function formatMoment(t: string | null | undefined): string {
  if (!t) return "";
  const at = new Date(t.replace(" ", "T"));
  if (Number.isNaN(at.getTime())) return t;
  return at.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric",
                                        hour: "numeric", minute: "2-digit" });
}
