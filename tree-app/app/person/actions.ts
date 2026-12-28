"use server";

// Changes to people, all through dna-api. People in the WikiTree data are never edited: a
// parent link made on WikiTree is recorded as a parent override until the WikiTree data has
// it, and a new person goes into the private tree (with their real WikiTree ID if they have one).

import { revalidatePath } from "next/cache";
import { redirect, RedirectType } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError, getPerson, yes, type Person } from "@/lib/api";
import { change } from "@/lib/change";
import { displayName } from "@/lib/people";

const text = (f: FormData, k: string) => String(f.get(k) ?? "").replace(/\r\n/g, "\n").trim();
const fail = (e: unknown): FormState => {
  if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
  throw e;
};

type Role = "father" | "mother";
type Parents = Record<Role, string>;

/** The parents of someone from WikiTree, as they should be here. Only what differs from WikiTree
 *  is kept, as a parent override; nothing differs, no override. */
async function overrideParents(p: Person, want: Parents) {
  if (want.father === p.father && want.mother === p.mother) return;
  const row = (await api<Record<string, string>[]>("/tree-overrides")).find((r) => r.wikitree_id === p.wikitree_id);
  const own = (role: Role) => (row ? row[`wikitree_${role}`] : p[role]);
  const father = want.father === own("father") ? "" : want.father;
  const mother = want.mother === own("mother") ? "" : want.mother;
  const path = `/tree-overrides/${encodeURIComponent(p.wikitree_id)}`;
  if (father || mother) {
    await api(path, { method: "PUT", query: { father, mother, note: `set in tree-app ${new Date().toISOString().slice(0, 10)}` } });
  } else if (row) {
    await api(path, { method: "DELETE" });
  }
}

/** Give `child` this parent, keeping their other parent as it is. */
async function setParent(child: string, role: Role, parent: string) {
  const c = await getPerson(child);
  if (!c) throw new ApiError(404, "Person not found", `No person ${child}.`);
  if (yes(c.private)) {
    await api(`/tree-private/${encodeURIComponent(c.wikitree_id)}`, { method: "PATCH", query: { [role]: parent } });
  } else {
    await overrideParents(c, { father: c.father, mother: c.mother, [role]: parent });
  }
}

/** A WikiTree ID as typed, or taken from the address of the person's page. */
const cleanId = (s: string) => {
  const m = s.match(/wikitree\.com\/(?:wiki|genealogy)\/([^\s?#]+)/i);
  try { return (m ? decodeURIComponent(m[1]) : s).trim(); } catch { return s.trim(); }
};

const REAL_ID = /^[^\s*]+-[1-9]\d*$/;   // a made-up ID's number starts with 0
const MADE_UP_ID = /^[^\s*]+-0\d*$/;

const notAnId = (role: Role, id: string) =>
  new ApiError(400, "Not a WikiTree ID", `The ${role}'s WikiTree ID should look like Sample-412, not "${id}".`);

const notHere = (role: Role, id: string) =>
  new ApiError(404, `The ${role} isn't in this tree`, `Nobody here has the ID ${id}.`);

async function addPrivate(query: Record<string, string>) {
  const [row] = await api<{ wikitree_id: string }[]>("/tree-private", { method: "POST", query });
  return row.wikitree_id;
}

/** The parent chosen in a ParentFields group, as an ID in the tree ("" when none was). Anyone who
 *  has to be added for it is also put in `added`, so a failure later on can take them out again. */
async function readParent(f: FormData, role: Role, added: string[]): Promise<string> {
  const status = text(f, `${role}_status`);
  const sex = role === "father" ? "M" : "F";
  const id = cleanId(text(f, `${role}_id`));
  if (status === "here") {
    const known = await getPerson(id);
    if (!known) throw notHere(role, id);
    return known.wikitree_id;
  }
  if (status === "living") {
    // Someone living can have a WikiTree profile. The ID is all that is used of it: what is
    // entered here stays, and dna-api fetches only people who have died.
    const wikitreeId = cleanId(text(f, `${role}_wikitree_id`));
    if (wikitreeId) {
      // an ID that is here already, made up or not, means that person, not a second one
      const known = await getPerson(wikitreeId);
      if (known) return known.wikitree_id;
      if (MADE_UP_ID.test(wikitreeId)) throw notHere(role, wikitreeId);
      if (!REAL_ID.test(wikitreeId)) throw notAnId(role, wikitreeId);
    }
    const made = await addPrivate({
      wikitree_id: wikitreeId, given_names: text(f, `${role}_given_names`), last_name_birth: text(f, `${role}_last_name_birth`),
      birth_year: text(f, `${role}_birth_year`), sex, is_living: "true",
    });
    added.push(made);
    return made;
  }
  return status === "died" ? parentById(id, role, added) : cleanId(text(f, role));
}

/** The parent with this ID, given a stand-in if they aren't here yet: a private row under their
 *  real WikiTree ID, with the surname that ID starts with. It holds their place while
 *  dna-api fetches the profile from WikiTree, which it does as soon as the row is there. */
async function parentById(id: string, role: Role, added: string[]): Promise<string> {
  const known = await getPerson(id);
  if (known) return known.wikitree_id;
  if (!REAL_ID.test(id)) throw notAnId(role, id);
  const made = await addPrivate({
    wikitree_id: id, last_name_birth: id.replace(/-\d+$/, "").replaceAll("_", " "),
    sex: role === "father" ? "M" : "F", is_living: "false",
  });
  added.push(made);
  return made;
}

/** A change that may add people on the way (see readParent). If it fails they are taken out
 *  again, children before their parents, so that nothing of it is left to undo. */
function changeAdding<T>(label: string, work: (added: string[]) => Promise<T>): Promise<T> {
  return change(label, async () => {
    const added: string[] = [];
    try {
      return await work(added);
    } catch (e) {
      for (const id of added.reverse()) {
        await api(`/tree-private/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
      }
      throw e;
    }
  });
}

/** What to call someone in the list of changes. */
async function nameOf(id: string): Promise<string> {
  const p = await getPerson(id);
  return p && (p.given_names || p.last_name_birth) ? displayName(p) : id;
}

export async function addPerson(_: FormState, f: FormData): Promise<FormState> {
  let id: string;
  try {
    const name = [text(f, "given_names"), text(f, "last_name_birth")].filter(Boolean).join(" ");
    id = await changeAdding(`Added ${name || cleanId(text(f, "wikitree_id")) || "someone"}`, async (added) => {
      const father = await readParent(f, "father", added);
      const mother = await readParent(f, "mother", added);
      return addPrivate({
        wikitree_id: cleanId(text(f, "wikitree_id")), given_names: text(f, "given_names"),
        last_name_birth: text(f, "last_name_birth"), suffix: text(f, "suffix"),
        sex: text(f, "sex"), birth_year: text(f, "birth_year"),
        is_living: f.get("is_living") ? "true" : "false",
        father, mother, notes: text(f, "notes"),
      });
    });
  } catch (e) {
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
  try {
    await changeAdding(`Added the ${role} of ${await nameOf(child)}`, async (added) => {
      const parent = await readParent(f, role, added);
      if (!parent) throw new ApiError(400, `No ${role} given`, "Choose whether they are living first.");
      await setParent(child, role, parent);
    });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(child)}`, RedirectType.replace);
}

/** The parents of someone from WikiTree, whose details can't be changed here. */
export async function updateParents(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    await changeAdding(`Changed the parents of ${await nameOf(id)}`, async (added) => {
      const p = await getPerson(id);
      if (!p) throw new ApiError(404, "Person not found", `No person ${id}.`);
      const father = await readParent(f, "father", added);
      const mother = await readParent(f, "mother", added);
      await overrideParents(p, { father, mother });
    });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`, RedirectType.replace);
}

const DETAILS = ["given_names", "last_name_birth", "suffix", "sex", "birth_year", "notes"] as const;

/** A private person's details and parents, from the Edit details screen. */
export async function updatePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    await changeAdding(`Edited ${await nameOf(id)}`, async (added) => {
      const p = await getPerson(id);
      if (!p) throw new ApiError(404, "Person not found", `No person ${id}.`);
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
      for (const role of ["father", "mother"] as const) {
        const parent = await readParent(f, role, added);
        if (parent) query[role] = parent;
        else if (p[role]) clear.push(role);
      }
      await api(`/tree-private/${encodeURIComponent(p.wikitree_id)}`, { method: "PATCH", query: { ...query, clear: clear.join(",") } });
    });
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`, RedirectType.replace);
}

export async function renamePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id"), newId = text(f, "new_id");
  try {
    await change(`Changed the ID of ${await nameOf(id)} to ${newId}`,
      () => api(`/tree-private/${encodeURIComponent(id)}/rename`, { method: "POST", query: { new_id: newId } }));
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(newId)}`);
}

export async function deletePrivate(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  try {
    await change(`Deleted ${await nameOf(id)}`,
      () => api(`/tree-private/${encodeURIComponent(id)}`, { method: "DELETE" }));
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
    await change(`Changed the tags of ${await nameOf(id)}`, () =>
      api(`/people/${encodeURIComponent(id)}/tags`, {
        method: "PATCH",
        query: {
          add_tags: after.filter((t) => !lower(before).includes(t.toLowerCase())).join(";"),
          remove_tags: before.filter((t) => !lower(after).includes(t.toLowerCase())).join(";"),
        },
      }));
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`);
}

/** The private notes on a person, on WikiTree or not. Blank removes them. */
export async function saveNotes(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id"), notes = text(f, "notes");
  try {
    const path = `/people/${encodeURIComponent(id)}/notes`;
    const p = await getPerson(id);
    if (!p) throw new ApiError(404, "Person not found", `No person ${id}.`);
    if (notes !== p.notes) {
      await change(`Changed the notes on ${await nameOf(id)}`, () =>
        api(path, notes ? { method: "PUT", query: { notes } } : { method: "DELETE" }));
    }
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(id)}`, RedirectType.replace);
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
