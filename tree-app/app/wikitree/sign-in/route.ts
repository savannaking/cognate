import { randomUUID } from "node:crypto";
import type { NextRequest } from "next/server";
import { api, type WikiTreeStatus } from "@/lib/api";

/** On to WikiTree's own login page, which comes back to ../signed-in. Link to this with a plain
 *  <a>: a <Link> would fetch it ahead of time. */
export async function GET(req: NextRequest) {
  const here = `http://${req.headers.get("host")}`;
  const { sign_in_url } = await api<WikiTreeStatus>("/wikitree");
  if (!sign_in_url) return new Response(null, { status: 303, headers: { location: `${here}/wikitree` } });
  // Only a login that was started here is taken up: the address it returns to has a secret in it.
  const state = randomUUID();
  return new Response(null, {
    status: 303,
    headers: {
      location: sign_in_url + encodeURIComponent(`${here}/wikitree/signed-in/${state}`),
      "set-cookie": `sign_in_state=${state}; Path=/wikitree/signed-in; Max-Age=1800; HttpOnly; SameSite=Lax`,
    },
  });
}
