import type { NextRequest } from "next/server";
import { api, ApiError } from "@/lib/api";

/** Where WikiTree's login page comes back to, with an authcode. */
export async function GET(req: NextRequest, { params }: { params: Promise<{ state: string }> }) {
  const { state } = await params;
  const go = (path: string) => {
    const headers = new Headers({ location: `http://${req.headers.get("host")}${path}` });
    for (const name of ["sign_in_state", "wikitree_cookies"]) {
      headers.append("set-cookie", `${name}=; Path=/wikitree/signed-in; Max-Age=0`);
    }
    return new Response(null, { status: 303, headers });
  };
  const problem = (text: string) => go(`/wikitree?problem=${encodeURIComponent(text)}`);

  if (state !== req.cookies.get("sign_in_state")?.value) return problem("That sign-in had expired. Try again.");
  const authcode = req.nextUrl.searchParams.get("authcode");
  if (!authcode) return problem("WikiTree didn't sign you in.");
  try {
    // The desktop app (desktop/src/sign-in.js) puts the cookies of its WikiTree window here.
    const left = req.cookies.get("wikitree_cookies")?.value;
    const cookies = left ? JSON.parse(Buffer.from(left, "base64url").toString("utf8")) : {};
    await api("/wikitree/session", { method: "POST", contentType: "application/json", body: JSON.stringify({ authcode, cookies }) });
  } catch (e) {
    if (e instanceof ApiError) return problem(e.message);
    throw e;
  }
  return go("/wikitree/you");
}
