"use server";

// Asking dna-api to fetch from WikiTree. It does so in the background, so these return at once.

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import type { FormState } from "@/components/ActionForm";
import { api, ApiError } from "@/lib/api";

async function ask(path: string, method = "POST"): Promise<FormState> {
  try {
    await api(path, { method });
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

/** One person and all their ancestors. */
export async function fetchPerson(_: FormState, f: FormData): Promise<FormState> {
  return ask(`/people/${encodeURIComponent(String(f.get("id") ?? ""))}/wikitree`);
}

/** Whoever is signed in to WikiTree and everyone above them; `already` is who they are here. */
export async function fetchFamily(_: FormState, f: FormData): Promise<FormState> {
  const already = String(f.get("already") ?? "");
  const state = await ask(`/wikitree/family${already && already !== "no" ? `?already=${encodeURIComponent(already)}` : ""}`);
  if (state.error) return state;
  redirect("/wikitree");
}

export async function signOut(): Promise<FormState> {
  return ask("/wikitree/session", "DELETE");
}
