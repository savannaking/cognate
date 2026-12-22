"use server";

// Changes to people, all through dna-api. People in the WikiTree data are never edited: a
// parent link made on WikiTree is recorded as a parent override until the WikiTree data has
// it, and a new person goes into the private tree (with their real WikiTree ID if they have one).

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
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

export async function addPerson(_: FormState, f: FormData): Promise<FormState> {
  const child = text(f, "child");
  const role = text(f, "role") as "father" | "mother" | "";
  let id: string;
  try {
    const [row] = await api<{ wikitree_id: string }[]>("/tree-private", {
      method: "POST",
      query: {
        wikitree_id: text(f, "wikitree_id"), given_names: text(f, "given_names"),
        last_name_birth: text(f, "last_name_birth"), suffix: text(f, "suffix"),
        sex: text(f, "sex"), birth_year: text(f, "birth_year"),
        is_living: f.get("is_living") ? "true" : "false",
        father: text(f, "father"), mother: text(f, "mother"), notes: text(f, "notes"),
      },
    });
    id = row.wikitree_id;
    if (child && (role === "father" || role === "mother")) await setParent(child, role, id);
  } catch (e) {
    return fail(e);
  }
  revalidatePath("/", "layout");
  redirect(`/person/${encodeURIComponent(child && role ? child : id)}`);
}

export async function setParents(_: FormState, f: FormData): Promise<FormState> {
  const id = text(f, "id");
  const father = text(f, "father"), mother = text(f, "mother");
  try {
    const p = await getPerson(id);
    if (!p) return { error: { title: "Person not found", message: `No person ${id}.` } };
    if (yes(p.private)) {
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
