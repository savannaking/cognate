"use client";

import { createContext, useContext, useState } from "react";

/** One "Smallest segment" value shared by every DNA tool on a page: the input sits once in the
 *  DNA header, and each tool's form carries the current value in a hidden min_cm field.
 *  dna-api checks the number (a bad one comes back as the form's error). */
const MinCmContext = createContext<[string, (v: string) => void]>(["7", () => {}]);

export function MinCmProvider({ children, initial = "7" }: { children: React.ReactNode; initial?: string }) {
  const state = useState(initial);
  return <MinCmContext.Provider value={state}>{children}</MinCmContext.Provider>;
}

export function MinCmInput() {
  const [value, setValue] = useContext(MinCmContext);
  return (
    <label className="min-cm">
      Smallest segment
      <input type="number" min="1" step="0.1" value={value} onChange={(e) => setValue(e.target.value)} />
      cM
    </label>
  );
}

export function MinCmField() {
  const [value] = useContext(MinCmContext);
  return <input type="hidden" name="min_cm" value={value} />;
}
