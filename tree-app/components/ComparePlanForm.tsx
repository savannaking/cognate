"use client";

import { useState } from "react";

/** Pick a testing company and a tag group, then plan the comparisons still missing there.
 *
 * Tags are on people, so a kit is in a group through its person. Only the tags with a kit on
 * the chosen company are offered, since a plan for any other would come back empty. */
export default function ComparePlanForm({ tagsBySite, site: initialSite = "", tag: initialTag = "" }:
  { tagsBySite: Record<string, string[]>; site?: string; tag?: string }) {
  const sites = Object.keys(tagsBySite);
  const [site, setSite] = useState(sites.includes(initialSite) ? initialSite : sites[0] ?? "");
  const tags = tagsBySite[site] ?? [];
  const [tag, setTag] = useState(initialTag);
  const chosen = tags.includes(tag) ? tag : tags[0] ?? "";

  return (
    <form className="search-form" action="/dna/compare">
      <label>Comparisons still needed, on
        <select name="site" value={site} onChange={(e) => setSite(e.target.value)}>
          {sites.map((s) => <option key={s}>{s}</option>)}
        </select>
      </label>
      <label>Tag group
        <select name="tag" value={chosen} onChange={(e) => setTag(e.target.value)}
          disabled={tags.length === 0}>
          {tags.length === 0
            ? <option value="">no tagged kits on this site</option>
            : tags.map((t) => <option key={t}>{t}</option>)}
        </select>
      </label>
      <button type="submit" disabled={!chosen}>Plan comparisons</button>
    </form>
  );
}
