"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

/** The top bar's Back. The desktop window has no browser buttons of its own. */
export default function BackButton() {
  const router = useRouter();
  const path = usePathname();
  const [can, setCan] = useState(false);

  useEffect(() => {
    // Chromium's Navigation API knows whether there is a page of ours to go back to; without
    // it, the length of the history is the closest thing.
    const nav = (window as { navigation?: EventTarget & { canGoBack: boolean } }).navigation;
    const check = () => setCan(nav ? nav.canGoBack : window.history.length > 1);
    check();
    nav?.addEventListener("currententrychange", check);
    return () => nav?.removeEventListener("currententrychange", check);
  }, [path]);

  return (
    <button type="button" className="back" onClick={() => router.back()} disabled={!can}>
      <span aria-hidden="true">←</span> Back
    </button>
  );
}
