"use server";

// Undoing what was done in the app, and doing it again (dna-api: undoChange, redoChange).

import { revalidatePath } from "next/cache";
import { redirect, RedirectType } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError, getPerson } from "@/lib/api";

interface Undone { label: string; undone: boolean; people: string[] }

/** Where to be afterwards: the same page, unless it was about someone or something that is gone
 *  again, or is a page with nothing to see of it (a delete ends on the search page). */
async function pageAfter(at: string, people: string[]): Promise<string | null> {
  const someone = people.length ? `/person/${encodeURIComponent(people[0])}` : null;
  const person = /^\/person\/([^/]+)/.exec(at)?.[1];
  if (person && person !== "new") {
    return await getPerson(decodeURIComponent(person)) ? null : someone ?? "/";
  }
  const kit = /^\/dna\/kit\/([^/]+)/.exec(at)?.[1];
  if (kit) return await api(`/kits/${kit}`).then(() => null, () => "/dna");
  return at === "/" || at === "/merge" ? someone : null;
}

/** `at`: the page it was asked from, when that is not the list of changes. */
export async function undoChange(_: FormState, f: FormData): Promise<FormState> {
  const at = String(f.get("at") ?? "");
  let next: string | null;
  try {
    const done = await api<Undone>(
      `/changes/${encodeURIComponent(String(f.get("change_id")))}/${f.get("redo") ? "redo" : "undo"}`, { method: "POST" });
    next = await pageAfter(at, done.people);
  } catch (e) {
    if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
    throw e;
  }
  revalidatePath("/", "layout");
  if (next) redirect(next, RedirectType.replace);
  return {};
}
