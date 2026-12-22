"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError } from "@/lib/api";
import { change } from "@/lib/change";
import { SITE_FIELDS, type KitDetail } from "@/lib/kits";

const text = (f: FormData, k: string) => String(f.get(k) ?? "").replace(/\r\n/g, "\n").trim();
/** The fields a kit on this site can have: notes and the person for every kit, then the site's own. */
const fields = (site: string) => ["notes", "wikitree_id", ...(SITE_FIELDS[site] ?? [])] as (keyof KitDetail)[];

export async function addKit(_: FormState, f: FormData): Promise<FormState> {
  let ref: string;
  try {
    const site = text(f, "site");
    const query: Record<string, string> = { site };
    for (const k of fields(site)) query[k] = text(f, k);
    const [row] = await change(`Added a DNA test for ${query.wikitree_id || "someone"}`,
      () => api<KitDetail[]>("/kits", { method: "POST", query }));
    ref = row.ged_id || row.kit_id;
  } catch (e) {
    if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
    throw e;
  }
  revalidatePath("/", "layout");
  redirect(`/dna/kit/${ref}`);
}

export async function updateKit(_: FormState, f: FormData): Promise<FormState> {
  const kit = text(f, "kit");
  let ref: string;
  try {
    const [old] = await api<KitDetail[]>(`/kits/${kit}`);
    const query: Record<string, string> = {};
    const clear: string[] = [];
    for (const k of fields(old.site)) {
      const v = text(f, k);
      if (v && v !== old[k]) query[k] = v;
      else if (!v && old[k] && k !== "wikitree_id" && k !== "ged_id") clear.push(k);
    }
    query.clear = clear.join(",");
    const [row] = await change(`Edited DNA test ${kit}`,
      () => api<KitDetail[]>(`/kits/${kit}`, { method: "PATCH", query }));
    ref = row.ged_id || row.kit_id;
  } catch (e) {
    if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
    throw e;
  }
  revalidatePath("/", "layout");
  redirect(`/dna/kit/${ref}`);
}
