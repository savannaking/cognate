"use client";

import { useState } from "react";
import { SITE_FIELDS, SITES, type KitDetail } from "@/lib/kits";

/** The site and the fields that site keeps. A new kit picks its site, and the fields follow;
 * a kit's site can't be changed, so an existing one shows its own fields only. */
export default function KitSiteFields({ k, fixed }: { k?: Partial<KitDetail>; fixed: boolean }) {
  const [site, setSite] = useState(k?.site ?? "GEDmatch");
  const has = (f: string) => SITE_FIELDS[site]?.includes(f);
  return (
    <>
      {fixed
        ? <input type="hidden" name="site" value={site} />
        : (
          <label>Site
            <select name="site" value={site} onChange={(e) => setSite(e.target.value)}>
              {SITES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
        )}
      {has("ged_id") && <label>GEDmatch number<input name="ged_id" defaultValue={k?.ged_id ?? ""} required placeholder="like AB1234567" /></label>}
      {has("ancestry_id") && <label>Ancestry test ID<input name="ancestry_id" defaultValue={k?.ancestry_id ?? ""} placeholder="the UUID in a match page's URL" /></label>}
      {has("ftdna_kit") && <label>FTDNA kit number<input name="ftdna_kit" defaultValue={k?.ftdna_kit ?? ""} /></label>}
      {has("mh_id") && <label>MyHeritage kit ID<input name="mh_id" defaultValue={k?.mh_id ?? ""} /></label>}
      {has("y_haplogroup") && <label>Y haplogroup<input name="y_haplogroup" defaultValue={k?.y_haplogroup ?? ""} placeholder="as the test reported it" /></label>}
      {has("mt_haplogroup") && <label>mtDNA haplogroup<input name="mt_haplogroup" defaultValue={k?.mt_haplogroup ?? ""} placeholder="as the test reported it" /></label>}
    </>
  );
}
