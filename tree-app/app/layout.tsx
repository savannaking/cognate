import type { Metadata } from "next";
import { Inter, Newsreader } from "next/font/google";
import Link from "next/link";
import BackButton from "@/components/BackButton";
import LastChange from "@/components/LastChange";
import ReloadButton from "@/components/ReloadButton";
import { api, type Change } from "@/lib/api";
import "./globals.css";

// Every page shows live data from dna-api and the database: render on each request.
export const dynamic = "force-dynamic";

// Downloaded when the app is built and served from here, so opening cognate asks Google for nothing.
const newsreader = Newsreader({ subsets: ["latin", "latin-ext"], axes: ["opsz"], variable: "--font-newsreader" });
const inter = Inter({ subsets: ["latin", "latin-ext"], variable: "--font-inter" });

export const metadata: Metadata = {
  title: { default: "Cognate", template: "%s · Cognate" },
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // without it the page still works, and says itself when dna-api is down
  const [last] = await api<Change[]>("/changes", { query: { limit: 1 } }).catch(() => []);
  return (
    <html lang="en" className={`${newsreader.variable} ${inter.variable}`}>
      <body>
        <header className="site-header">
          <div className="site-header-inner">
            <div className="page-buttons"><BackButton /><ReloadButton /></div>
            <nav className="nav">
              <Link href="/" className="brand">Cognate</Link>
              <Link href="/person/new">Add person</Link>
              <Link href="/dna">DNA tests</Link>
              <Link href="/wikitree">WikiTree</Link>
              <Link href="/backup">Backup</Link>
            </nav>
            <form action="/" className="header-search">
              <input name="surname" placeholder="Surname or WikiTree ID" aria-label="Search surname" />
              <button type="submit">Search</button>
            </form>
          </div>
        </header>
        {last && <LastChange key={`${last.change_id} ${last.undone_at}`} change={last} />}
        <main>{children}</main>
      </body>
    </html>
  );
}
