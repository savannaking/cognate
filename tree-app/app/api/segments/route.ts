import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";

// The segment upload: the browser sends the downloaded CSV (or a saved 23andMe page) as the body, with ?kits= (GEDmatch),
// ?mine= and ?match= (MyHeritage) and ?dry_run=; dna-api's importSegments stores it.
export async function POST(req: Request) {
  const q = new URL(req.url).searchParams;
  try {
    const out = await api("/segments/import", {
      method: "POST", body: await req.text(), contentType: "text/csv",
      query: { kits: q.get("kits") || undefined, mine: q.get("mine") || undefined,
               match: q.get("match") || undefined, dry_run: q.get("dry_run") === "true" },
    });
    return NextResponse.json(out);
  } catch (e) {
    if (e instanceof ApiError) return NextResponse.json({ title: e.title, detail: e.message }, { status: e.status });
    throw e;
  }
}
