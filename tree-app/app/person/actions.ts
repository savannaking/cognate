"use server";

// Changes to people, all through dna-api. People in the WikiTree data are never edited: a
// parent link made on WikiTree is recorded as a parent override until the WikiTree data has
// it, and a new person goes into the private tree (with their real WikiTree ID if they have one).

import { revalidatePath } from "next/cache";
import { redirect, RedirectType } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError, getPerson, yes } from "@/lib/api";

const text = (f: FormData, k: string) => String(f.get(k) ?? "").replace(/\r\n/g, "\n").trim();
const fail = (e: unknown): FormState => {
  if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
  throw e;
};

/** Give `child` this parent, keeping their other parent as it is. */
async function setParent(child: string, role: "father" | "mother", parent: string) {
  const c = await getPerson(child);
  if (!c) throw new ApiError(404, "Person not found", `No person ${child}.`);
  if (yes(c.private)) {
    await api(`/tree-private/${encodeURIComponent(c.wikitree_id)}`, { method: "PATCH", query: { [role]: parent } });
  } else {
    // an override row holds both parents (blank = WikiTree's), so carry the other one over
    const other = role === "father" ? "mother" : "father";
    await api(`/tree-overrides/${encodeURIComponent(c.wikitree_id)}`, {
      method: "PUT",
      query: { [role]: parent, [other]: c[other] || undefined, note: `set in tree-app ${new Date().toISOString().slice(0, 10)}` },
    });
  }
  return c.wikitree_id;
}

/** A WikiTree ID as typed, or taken from the address of the person's page. */
const cleanId = (s: string) => {
  const m = s.match(/wikitree\.com\/(?:wiki|genealogy)\/([^\s?#]+)/i);
  try { return (m ? decodeURIComponent(m[1]) : s).trim(); } catch { return s.trim(); }
};

const REAL_ID = /^[^\s*]+-[1-9]\d*$/;   // a made-up ID's number starts with 0

async function addPrivate(query: Record<string, string>) {
  const [row] = await api<{ wikitree_id: string }[]>("/tree-private", { method: "POST", query });
  return row.wikitree_id;
}

/** The parent chosen in a ParentFields group, as an ID in the tree ("" when none was). Anyone who
 *  has to be added for it is also put in `added`, so a failure later on can take them out again. */
async function readParent(f: FormData, role: "father" | "mother", added: string[]): Promise<string> {
  const status = text(f, `${role}_status`);
  const sex = role === "father" ? "M" : "F";
  const id = cleanId(text(f, `${role}_id`));
  if (status === "living" && !id) {
    const made = await addPrivate({
      given_names: text(f, `${role}_given_names`), last_name_birth: text(f, `${role}_last_name_birth`),
      birth_year: text(f, `${role}_birth_year`), sex, is_living: "true",
    });
    added.push(made);
    return made;
  }
  if (status === "living") {
    const known = await getPerson(id);
    if (!known) throw new ApiError(404, `The ${role} isn't in this tree`, `Nobody here has the ID ${id}.`);
    return known.wikitree_id;
  }
  return status === "died" ? parentById(id, role, added) : cleanId(text(f, role));
}

/** The parent with this ID, given a stand-in if they aren't here yet: a private row under their
 *  real WikiTree ID, with the surname that ID starts with. It holds their place while
 *  dna-api fetches the profile from WikiTree, which it does as soon as the row is there. */
async function parentById(id: string, role: "father" | "mother", added: string[]): Promise<string> {
  const known = await getPerson(id);
  if (known) return known.wikitree_id;
  if (!REAL_ID.test(id)) {
    throw new ApiError(400, "Not a WikiTree ID", `The ${role}'s WikiTree ID should look like Sample-412, not "${id}".`);
  }
  const made = await addPrivate({
    wikitree_id: id, last_name_birth: id.replace(/-\d+$/, "").replaceAll("_", " "),
    sex: role === "father" ? "M" : "F", is_living: "false",
  });
  added.push(made);
  return made;
}

/** Takes out the people a failed submission had already added, children before their parents. */
async function undo(added: string[]) {
  for (const id of added.reverse()) {
    await api(`/tree-private/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
  }
}

export async function addPerson(_: FormState, f: FormData): Promise<FormState> {
  const added: string[] = [];
  let id: string;
  try {
    const father = await readParent(f, "father", added);
    const mother = await readParent(f, "mother", added);
    id = await addPrivate({
      wikitree_id: cleanId(text(f, "wikitree_id")), given_names: text(f, "given_names"),
      last_name_birth: text(f, "last_name_birth"), suffix: text(f, "suffix"),
      sex: text(f, "sex"), birth_year: text(f, "birth_year"),
      is_living: f.get("is_living") ? "true" : "false",
      father, mother, notes: text(f, "notes"),
    });
  } catch (e) {
    await undo(added);
    return fail(e);
  }
  revalidatePath("/", "layout");
  // replace: Back skips the form that has just been used
  redirect(`/person/${encodeURIComponent(id)}`, RedirectType.replace);
}

/** Adds one parent to someone already in the tree. */
export async function addParent(_: FormState, f: FormData): Promise<FormState> {
  const child = text(f, "child");
  const role = text(f, "role");
  if (role !== "father" && role !== "mother") return { error: { title: "Which parent?", message: "Open this page from the child's profile." } };
  const added: string[] = [];
  try {
    const parent = await readParent(f, role, added);
    if (!parent) return { error: { title: `No ${role} given`, message: "Choose whether they are living first." } };
    await setParent(child, role, parent);
  } catch (e) {
    await undo(added);
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(child)}`, RedirectType.replace);
}

export async function setParents(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  let father = cleanId(text(f, "father")), mother = cleanId(text(f, "mother"));
  const added: string[] = [];
  try {
    const p = await getPerson(id);
    if (!p) return { error: { title: "Person not found", message: `No person ${id}.` } };
    if (yes(p.private)) {
      if (father) father = await parentById(father, "father", added);
      if (mother) mother = await parentById(mother, "mother", added);
      const clear = [!father && p.father && "father", !mother && p.mother && "mother"].filter(Boolean).join(",");
      await api(`/tree-private/${encodeURIComponent(p.wikitree_id)}`, {
        method: "PATCH", query: { father, mother, clear },
      });
    } else if (father !== p.father || mother !== p.mother) {
      if (!father && !mother) {
        await api(`/tree-overrides/${encodeURIComponent(p.wikitree_id)}`, { method: "DELETE" }).catch((e) => {
          if (!(e instanceof ApiError && e.status === 404)) throw e;
        });
      } else {
        await api(`/tree-overrides/${encodeURIComponent(p.wikitree_id)}`, {
          method: "PUT",
          query: { father, mother, note: `set in tree-app ${new Date().toISOString().slice(0, 10)}` },
        });
      }
    }
  } catch (e) {
    await undo(added);
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`);
}

const DETAILS = ["given_names", "last_name_birth", "suffix", "sex", "birth_year", "notes"] as const;

export async function updatePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    const p = await getPerson(id);
    if (!p) return { error: { title: "Person not found", message: `No person ${id}.` } };
    const old: Record<string, string> = {
      given_names: p.given_names, last_name_birth: p.last_name_birth, suffix: p.suffix,
      sex: p.sex, birth_year: p.birth_date, notes: p.notes,
    };
    const query: Record<string, string> = { is_living: f.get("is_living") ? "true" : "false" };
    const clear: string[] = [];
    for (const k of DETAILS) {
      const v = text(f, k);
      if (v) query[k] = v;
      else if (old[k]) clear.push(k);
    }
    await api(`/tree-private/${encodeURIComponent(p.wikitree_id)}`, { method: "PATCH", query: { ...query, clear: clear.join(",") } });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`);
}

export async function renamePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id"), newId = text(f, "new_id");
  try {
    await api(`/tree-private/${encodeURIComponent(id)}/rename`, { method: "POST", query: { new_id: newId } });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(newId)}`);
}

export async function deletePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    await api(`/tree-private/${encodeURIComponent(id)}`, { method: "DELETE" });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect("/");
}

const splitTags = (s: string) => s.split(/[;,]/).map((t) => t.trim()).filter(Boolean);

/** A person's tags (Paternal, Maternal, Research): the ones added and taken off since the form loaded. */
export async function tagPerson(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    const before = splitTags(text(f, "old_tags")), after = splitTags(text(f, "tags"));
    const lower = (xs: string[]) => xs.map((x) => x.toLowerCase());
    await api(`/people/${encodeURIComponent(id)}/tags`, {
      method: "PATCH",
      query: {
        add_tags: after.filter((t) => !lower(before).includes(t.toLowerCase())).join(";"),
        remove_tags: before.filter((t) => !lower(after).includes(t.toLowerCase())).join(";"),
      },
    });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`);
}

/** Work out which ancestors this tester's shared segments came down through, and store it.
 *  Running it again replaces what this tester's kits contributed and leaves the rest. */
export async function reconstructAncestors(_: FormState, f: FormData): Promise<FormState> {
  const who = text(f, "wikitree_id");
  try {
    const rows = await api<{ ancestor: string; cm: string }[]>(
      `/people/${encodeURIComponent(who)}/reconstruct`,
      // no max_gens: the walk goes as far as the evidence takes it
      { method: "POST", query: { min_cm: text(f, "min_cm") || undefined } });
    revalidatePath(`/person/${who}`);
    for (const r of rows) revalidatePath(`/person/${r.ancestor}/reconstruction`);
    return { ok: rows.length === 0
      ? "No segment could be put on one ancestor yet: every match either shares more than one line with this tester or is not placed in the tree."
      : `Segments assigned to ${rows.length} ancestor${rows.length === 1 ? "" : "s"}: ${rows.map((r) => `${r.ancestor} (${r.cm} cM)`).join(", ")}.` };
  } catch (e) {
    return fail(e);
  }
}
