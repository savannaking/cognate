"use server";

// Asking dna-api to fetch from WikiTree. It does so in the background, so these return at once.

import { revalidatePath } from "next/cache";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError } from "@/lib/api";

async function ask(path: string): Promise<FormState> {
  try {
    await api(path, { method: "POST" });
  } catch (e) {
    if (e instanceof ApiError) return { error: { title: e.title, message: e.message } };
    throw e;
  }
  revalidatePath("/", "layout");
  return {};
}

export async function refreshAll(): Promise<FormState> {
  return ask("/wikitree/refresh");
}

/** One person and four generations of their ancestors. */
export async function fetchPerson(_: FormState, f: FormData): Promise<FormState> {
  return ask(`/people/${encodeURIComponent(String(f.get("id") ?? ""))}/wikitree`);
}
