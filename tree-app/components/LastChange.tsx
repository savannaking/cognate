"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import UndoForm from "@/components/UndoForm";
import type { Change } from "@/lib/api";

const SHOWN_FOR = 15 * 60_000;

/** What was just done, with Undo, under the top bar for a while after it. */
export default function LastChange({ change }: { change: Change }) {
  const path = usePathname();
  const [shown, setShown] = useState(false);      // the clock is only read in the browser

  useEffect(() => {
    const left = Date.parse(change.undone_at ?? change.made_at) + SHOWN_FOR - Date.now();
    if (left <= 0) return;
    setShown(true);
    const timer = setTimeout(() => setShown(false), left);
    return () => clearTimeout(timer);
  }, [change.made_at, change.undone_at]);

  if (!shown || path === "/changes") return null;
  return (
    <div className="last-change" role="status">
      <div className="bar">
        <span className="what">{change.undone_at ? `Undone: ${change.label}` : change.label}</span>
        <UndoForm change={change} at={path} />
        <Link href="/changes" className="small">Recent changes</Link>
        <button type="button" className="quiet" aria-label="Dismiss" onClick={() => setShown(false)}>×</button>
      </div>
    </div>
  );
}
