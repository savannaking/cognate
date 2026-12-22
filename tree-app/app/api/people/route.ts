import { NextResponse } from "next/server";
import { ApiError, searchPeople } from "@/lib/api";

// For the person picker: ?q=surname [given names] [birth year], e.g. "sample john 1820".
export async function GET(req: Request) {
  const q = new URL(req.url).searchParams.get("q")?.trim() ?? "";
  const words = q.split(/\s+/).filter(Boolean);
  const year = words.find((x) => /^\d{4}$/.test(x));
  const [surname, ...given] = words.filter((x) => x !== year);
  if (!surname || surname.replace("*", "").length < 2) return NextResponse.json([]);
  try {
    const rows = await searchPeople({
      surname, given: given.join(" ") || undefined, limit: 30,
      born_from: year ? Number(year) - 10 : undefined, born_to: year ? Number(year) + 10 : undefined,
    });
    return NextResponse.json(rows);
  } catch (e) {
    if (e instanceof ApiError) return NextResponse.json({ error: e.message }, { status: e.status });
    throw e;
  }
}
