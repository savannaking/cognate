// Calls to dna-api (../dna-api), which reads the WikiTree data, the private people and the
// parent overrides as one tree, and holds the DNA kits. Everything the app shows about people
// and kits goes through it, so there is one place that knows the tree.
//
// dna-api answers CSV by default; with Accept: application/json it sends each CSV row as an
// object of strings ("" for blank, "yes"/"no" for flags, ';' between list items).

const BASE = process.env.DNA_API_URL ?? "http://127.0.0.1:8010";

export class ApiError extends Error {
  constructor(public status: number, public title: string, detail: string) {
    super(detail);
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

function url(path: string, query?: Query) {
  const u = new URL(path, BASE);
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") u.searchParams.set(k, String(v));
  }
  return u;
}

// Headers for the change being made (lib/change.ts, which only the server can load; parts of this
// file are used in the browser too).
let extraHeaders: () => Record<string, string> | undefined = () => undefined;
export const sendWith = (headers: typeof extraHeaders) => { extraHeaders = headers; };

/** What every request to dna-api needs: in the desktop app, the secret that shows it comes from here. */
export function apiHeaders(): Record<string, string> {
  const secret = process.env.DNA_API_SECRET;
  return { ...(secret ? { "x-cognate-secret": secret } : {}), ...extraHeaders() };
}

export async function api<T>(
  path: string,
  opts: { method?: string; query?: Query; body?: string; contentType?: string } = {},
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url(path, opts.query), {
      method: opts.method ?? "GET",
      headers: { accept: "application/json", ...apiHeaders(), ...(opts.contentType ? { "content-type": opts.contentType } : {}) },
      body: opts.body,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(503, "dna-api is not running",
      `Could not reach dna-api at ${BASE}. ${process.env.COGNATE_DESKTOP
        ? "Close cognate and open it again." : "Start everything with start.ps1 in the cognate folder."}`);
  }
  const text = await res.text();
  let data: unknown = text;
  try { data = JSON.parse(text); } catch { /* plain text */ }
  if (!res.ok) {
    const p = data as { title?: string; detail?: string };
    throw new ApiError(res.status, p?.title ?? res.statusText, p?.detail ?? text);
  }
  return data as T;
}

/** Pass a browser's request on to dna-api, and its answer back, as they are: for files, which are
 *  too big to hold as text. */
export async function passOn(req: Request, path: string): Promise<Response> {
  const problem = (status: number, title: string, detail: string) => Response.json({ title, detail }, { status });
  let res: Response;
  try {
    res = await fetch(url(path, Object.fromEntries(new URL(req.url).searchParams)), {
      method: req.method, body: req.body, cache: "no-store", duplex: "half",
      headers: { accept: "application/json", ...apiHeaders() },
    } as RequestInit);
  } catch {
    return problem(503, "dna-api is not running", "cognate's own server didn't answer. Close cognate and open it again.");
  }
  const headers = new Headers({ "cache-control": "no-store" });
  for (const h of ["content-type", "content-disposition"]) {
    const v = res.headers.get(h);
    if (v) headers.set(h, v);
  }
  return new Response(res.body, { status: res.status, headers });
}

export interface BackupCounts {
  private_people: number;
  wikitree_people: number;
  kits: number;
  matches: number;
  segments: number;
}
export interface BackupStatus {
  saved_at: string | null;
  here: BackupCounts;
  replaced: { replaced_at: string; counts: BackupCounts } | null;
}

export const yes = (v: string | undefined) => v === "yes";
export const list = (v: string | undefined) => (v ? v.split(";").filter(Boolean) : []);

/** A row from searchPeople / getPeople. */
export interface Summary {
  wikitree_id: string;
  private: string;
  placeholder: string;
  given_names: string;
  last_name_birth: string;
  last_name_current: string;
  suffix: string;
  sex: string;
  birth_date: string;
  death_date: string;
  birth_place: string;
  death_place: string;
  is_living: string;
  father: string;
  mother: string;
  ged_ids: string;
}

/** The row from getPerson. */
export interface Person {
  wikitree_id: string;
  private: string;
  placeholder: string;
  given_names: string;
  last_name_birth: string;
  suffix: string;
  sex: string;
  birth_date: string;
  birth_place: string;
  death_date: string;
  death_place: string;
  is_living: string;
  father: string;
  mother: string;
  children: string;
  ged_ids: string;
  kits: string;
  haplogroups: string;
  categories: string;
  tags: string;
  notes: string;
}

export async function getPerson(id: string): Promise<Person | null> {
  try {
    const [p] = await api<Person[]>(`/people/${encodeURIComponent(id)}`);
    return p ?? null;
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 400)) return null;
    throw e;
  }
}

/** Summaries for these IDs, keyed by ID (unknown IDs are left out). */
export async function getPeople(ids: string[]): Promise<Map<string, Summary>> {
  const want = [...new Set(ids.filter(Boolean))];
  const out = new Map<string, Summary>();
  for (let i = 0; i < want.length; i += 200) {
    const rows = await api<Summary[]>("/people", { query: { ids: want.slice(i, i + 200).join(";") } });
    for (const r of rows) out.set(r.wikitree_id, r);
  }
  return out;
}

export interface SearchQuery {
  surname: string;
  given?: string;
  born_from?: number;
  born_to?: number;
  place?: string;
  limit?: number;
}

export function searchPeople(q: SearchQuery) {
  return api<Summary[]>("/people/search", { query: { ...q } });
}

/** Something changed in the app (listChanges); undone_at says it doesn't stand any more. */
export interface Change {
  change_id: string;
  label: string;
  made_at: string;
  undone_at: string | null;
}

/** One fetch from WikiTree (dna-api's FetchJob). */
export interface FetchJob {
  kind: "ancestors" | "refresh";
  wikitree_id: string | null;
  state: "queued" | "running" | "done" | "failed";
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
  not_before: string;
  attempts: number;
  total: number | null;
  done: number;
  added: number;
  changed: number;
  message: string | null;
}
export interface WikiTreeStatus {
  on: boolean;
  people: number;
  refreshed_at: string | null;
  refresh: FetchJob | null;
  fetches: FetchJob[];
  signed_in: string | null;
  sign_in_url: string | null;
}
export interface PersonWikiTree {
  on: boolean;
  fetched_at: string | null;
  father_on_wikitree: boolean;
  mother_on_wikitree: boolean;
  fetch: FetchJob | null;
}

/** A made-up ID (Surname-0001): WikiTree never issues a number with a leading zero. */
export const isPlaceholder = (id: string) => /-0\d*$/.test(id);
export const WIKITREE_ID = /^[^\s*]+-\d+$/;
