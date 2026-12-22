"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

/** The top bar's Reload: gets the page's data again, keeping the place on the page and anything
 *  typed into a form. Called Reload because "Refresh" is fetching from WikiTree. */
export default function ReloadButton() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <button type="button" className="back" onClick={() => start(() => router.refresh())}
      disabled={pending} aria-busy={pending || undefined}>
      <span aria-hidden="true">↻</span> Reload
    </button>
  );
}
