import { api, passOn } from "@/lib/api";

// The backup itself, as a download. The desktop app knows when the file has been stored (its
// src/main.js says so to ../saved); a browser doesn't tell, so there a download counts as saved.
export async function GET(req: Request) {
  const res = await passOn(req, "/backup/file");
  if (res.ok && !process.env.COGNATE_DESKTOP) await api("/backup/saved", { method: "POST" });
  return res;
}
