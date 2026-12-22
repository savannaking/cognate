"use client";

import { useState } from "react";

/** The new person's WikiTree ID and whether they are living. A real WikiTree ID means
 *  someone who has died (living people are never put on WikiTree), so typing one unticks
 *  "living" unless it was set by hand. */
export default function IdAndLiving({ defaultId = "", defaultLiving }: { defaultId?: string; defaultLiving?: boolean }) {
  const [id, setId] = useState(defaultId);
  const [living, setLiving] = useState(defaultLiving ?? !defaultId);
  const [touched, setTouched] = useState(false);
  const real = /^[^\s*]+-[1-9]\d*$/.test(id.trim());

  return (
    <>
      <label>WikiTree ID (leave blank for a new private person)
        <input name="wikitree_id" value={id} placeholder="e.g. Sample-412"
          onChange={(e) => {
            setId(e.target.value);
            if (!touched) setLiving(!/^[^\s*]+-[1-9]\d*$/.test(e.target.value.trim()));
          }} />
      </label>
      <label className="check">
        <input type="checkbox" name="is_living" checked={living}
          onChange={(e) => { setLiving(e.target.checked); setTouched(true); }} />
        Living
      </label>
      <p className="help">
        {real
          ? "Someone already on WikiTree: make changes about them on WikiTree. This record stands in for them until the WikiTree data here has them."
          : "No WikiTree ID: a made-up ID like Surname-0001 is given, and the person stays private."}
      </p>
    </>
  );
}
