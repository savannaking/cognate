import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";

// "No match" in place of a MyHeritage segment file: ?mine= and ?match= are the pair, recorded
// by dna-api's recordNoMatch as compared and sharing nothing, dated today.
export async function POST(req: Request) {
  const q = new URL(req.url).searchParams;
  try {
    const out = await api("/segments/no-match", {
      method: "POST",
      query: { mine: q.get("mine") || undefined, match: q.get("match") || undefined,
               dry_run: q.get("dry_run") === "true" },
    });
    return NextResponse.json(out);
  } catch (e) {
    if (e instanceof ApiError) return NextResponse.json({ title: e.title, detail: e.message }, { status: e.status });
    throw e;
  }
}
