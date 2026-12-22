// A made-up WikiTree for the tests: its login page, and a member (Sample-1) with a living father
// whose own father has died. As on the real one, private profiles are only shown when signed in.
import http from "node:http";

const person = (Id, sex, year, Father, IsLiving) => ({
  Id, Name: `Sample-${Id}`, FirstName: `Person${Id}`, LastNameAtBirth: "Sample", Gender: sex,
  BirthDate: `${year}-00-00`, DeathDate: "0000-00-00", Father, Mother: 0, IsLiving, Privacy: IsLiving ? 20 : 60,
  Spouses: [], Categories: [],
});
const people = Object.fromEntries([
  person(1, "Female", 1980, 2, 1), person(2, "Male", 1950, 3, 1), person(3, "Male", 1920, 4, 0), person(4, "Male", 1890, 0, 0),
].map((p) => [p.Id, p]));

/** Starts it; the result is its address (for DNA_API_WIKITREE_URL) and a way to stop it. */
export async function fakeWikiTree() {
  const server = http.createServer(async (req, res) => {
    let body = "";
    for await (const chunk of req) body += chunk;
    const q = new URLSearchParams(body || new URL(req.url, "http://x").search);
    const signedIn = (req.headers.cookie ?? "").includes("wt_session=good");
    const json = (v) => { res.setHeader("content-type", "application/json"); res.end(JSON.stringify(v)); };
    if (q.get("action") === "clientLogin") {
      if (q.has("checkLogin")) return json({ clientLogin: { checkLogin: 1, result: signedIn && q.get("checkLogin") === "1" ? "ok" : "error" } });
      if (q.has("authcode")) return json({ clientLogin: signedIn && q.get("authcode") === "code" ? { result: "Success", userid: 1, username: "Sample-1" } : { result: "Illegal" } });
      if (q.has("doLogin")) {
        res.writeHead(302, { "set-cookie": "wt_session=good; path=/; HttpOnly", location: `${q.get("returnURL")}?authcode=code` });
        return res.end();
      }
      res.setHeader("content-type", "text/html");
      return res.end(`<title>Login</title><h1>Made-up WikiTree</h1><form method="POST" action="/api.php">
        <input type="hidden" name="action" value="clientLogin"><input type="hidden" name="doLogin" value="1">
        <input type="hidden" name="returnURL" value="${q.get("returnURL")}"><input type="submit" value="Log in"></form>`);
    }
    const found = {}, resultByKey = {};
    for (const key of (q.get("keys") ?? "").split(",")) {
      const p = people[key] ?? Object.values(people).find((x) => x.Name === key);
      resultByKey[key] = p ? { Id: p.Id } : { Id: null, status: "Invalid profile" };
      if (p && (signedIn || !p.IsLiving)) found[p.Id] = p;
    }
    json([{ status: "", resultByKey, people: found }]);
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  server.unref();
  return { url: `http://127.0.0.1:${server.address().port}/api.php`, stop: () => server.close() };
}

/** From the WikiTree page: signs in on the made-up login page, then has the family fetched. */
export async function signInAndFetch(app, page, { already, shot = async () => {} }) {
  await page.getByRole("link", { name: "WikiTree", exact: true }).first().click();
  const opening = app.waitForEvent("window");
  await page.getByRole("link", { name: "Sign in with WikiTree" }).click();
  const login = await opening;
  await login.getByRole("button", { name: "Log in" }).click();
  await page.getByRole("heading", { name: "You're signed in to WikiTree" }).waitFor({ timeout: 60_000 });
  if (already) await page.getByLabel("You are").selectOption(already);
  await shot("signed-in");
  await page.getByRole("button", { name: "Get my family" }).click();
  await page.getByText("Signed in as Sample-1").waitFor({ timeout: 30_000 });
  const end = Date.now() + 90_000;
  const great = new URL("/person/Sample-4", page.url()).href;
  while ((await page.request.get(great)).status() !== 200) {
    if (Date.now() > end) throw new Error("The family didn't arrive");
    await new Promise((r) => setTimeout(r, 1000));
  }
  await page.goto(new URL("/person/Sample-1", page.url()).href);
  await page.getByRole("link", { name: "Person2 Sample" }).first().waitFor();
}
