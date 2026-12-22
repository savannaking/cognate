"use server";

// Merging a duplicate private profile into the one that stays, through dna-api (mergePeople).
// The page sends every choice it shows: f:<field> radios, each "duplicate",
// "survivor" or (notes only) "both".

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError } from "@/lib/api";
import { change } from "@/lib/change";

interface Merged { merge_id: number; survivor: string }

export async function mergePeople(_: FormState, f: FormData): Promise<FormState> {
  const duplicate = String(f.get("duplicate") ?? "").trim();
  const survivor = String(f.get("survivor") ?? "").trim();
  const take: string[] = [], keep: string[] = [], both: string[] = [];
  for (const [k, v] of f.entries()) {
    const m = /^f:(.+)$/.exec(k);
    if (!m) continue;
    const name = m[1];
    if (v === "duplicate") take.push(name);
    else if (v === "survivor") keep.push(name);
    else if (v === "both") both.push(name);
  }
  let done: Merged;
  try {
    done = await change(`Merged ${duplicate} into ${survivor}`, () => api<Merged>("/merge", {
      method: "POST",
      query: { duplicate, survivor, take: take.join(","), keep: keep.join(","), both: both.join(",") },
    }));
  } catch (e) {
    if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
    throw e;
  }
  revalidatePath("/", "layout");
  redirect(`/merge?merged=${done.merge_id}&survivor=${encodeURIComponent(done.survivor)}`);
}
