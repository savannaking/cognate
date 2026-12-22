// Which requests are let in. There is no login, and a web page open in someone's browser can send
// requests to addresses on their own computer, so this refuses
//
// - a request to a name that isn't this computer's. A website can point its own name at 127.0.0.1
//   (DNS rebinding), and its pages then count as the same site as this one.
// - what a browser says another site's page sent, unless it only opens a page here: a link, or
//   WikiTree's login page coming back.
// - in the desktop app, anything not from the app's own window, which has a secret in a cookie
//   (../desktop/src/main.js). Other people's accounts on the computer can reach its address too.
//
// dna-api has the same checks (dna_api/guard.py). That no other site can show these pages inside
// its own is in next.config.ts.
import { timingSafeEqual } from "node:crypto";
import { type NextRequest, NextResponse } from "next/server";

const THIS_COMPUTER = new Set(["localhost", "127.0.0.1", "[::1]"]);

function same(a: string, b: string) {
  const [x, y] = [Buffer.from(a), Buffer.from(b)];
  return x.length === y.length && timingSafeEqual(x, y);
}

function refusal(req: NextRequest): string | null {
  const h = req.headers;
  const host = h.get("host") ?? "";
  const name = URL.canParse(`http://${host}`) ? new URL(`http://${host}`) : null;
  if (!name || name.host !== host.toLowerCase().replace(/:80$/, "") || !THIS_COMPUTER.has(name.hostname)) {
    return "cognate only answers to this computer's own name. Open it at localhost.";
  }
  const reads = req.method === "GET" || req.method === "HEAD";
  const origin = h.get("origin");
  const from = h.get("sec-fetch-site") ?? "none";
  const opensPage = reads && h.get("sec-fetch-mode") === "navigate" && h.get("sec-fetch-dest") === "document";
  if ((origin !== null && origin !== `http://${host}` && !opensPage)
    || (from !== "none" && from !== "same-origin" && !opensPage)) {
    return "cognate doesn't answer other websites.";
  }
  const secret = process.env.COGNATE_WINDOW_SECRET;
  if (secret && !same(req.cookies.get("cognate_window")?.value ?? "", secret)) {
    return "This is cognate's own address. Its pages only open in cognate's window.";
  }
  return null;
}

export function proxy(req: NextRequest) {
  const why = refusal(req);
  return why ? new NextResponse(why, { status: 403, headers: { "content-type": "text/plain; charset=utf-8" } }) : NextResponse.next();
}
