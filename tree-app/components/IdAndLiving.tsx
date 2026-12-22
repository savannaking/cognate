"use client";

import { useState } from "react";

/** The new person's WikiTree ID and whether they are living. Plenty of living people have a
 *  WikiTree profile, so an ID says nothing about that: they stay private here, and only someone
 *  who has died is copied from WikiTree. */
export default function IdAndLiving({ defaultId = "", defaultLiving }: { defaultId?: string; defaultLiving?: boolean }) {
  const [id, setId] = useState(defaultId);
  const [living, setLiving] = useState(defaultLiving ?? !defaultId);
  const real = /^[^\s*]+-[1-9]\d*$/.test(id.trim());

  return (
    <>
      <label>WikiTree ID, if any
        <input name="wikitree_id" value={id} placeholder="e.g. Sample-412"
          onChange={(e) => setId(e.target.value)} />
      </label>
      <label className="check">
        <input type="checkbox" name="is_living" checked={living}
          onChange={(e) => setLiving(e.target.checked)} />
        Living
      </label>
      <p className="help">
        {real && living
          ? "What you enter here stays private, on this computer. Nothing about living people is copied from WikiTree."
          : real
          ? "Someone already on WikiTree: make changes about them on WikiTree. Their profile and four generations of their ancestors are copied here in the background."
          : "No WikiTree ID: a made-up ID like Surname-0001 is given, and the person stays private."}
      </p>
    </>
  );
}
