import { api } from "./api";
import { withSuffix } from "./name";

/** A row from searchKits. */
export interface Kit {
  kit_id: string;
  ged_id: string;
  first_name: string;
  surname: string;
  /** The person's name suffix (Jr, Sr, III); "" when none. */
  suffix: string;
  wikitree_id: string;
  /** GEDmatch, Ancestry, 23andMe, FTDNA or MyHeritage; "" only on a few old kits with no site. */
  site: string;
  y_haplogroup: string;
  mt_haplogroup: string;
  tags: string;
  /** "yes" when the test is in your own account on that site, so a comparison can be run from
   * it (the "mine" side of a segment download); "" for everyone else's. */
  managed: string;
}

/** The row from getKit: the kit, and its person's name and sex (first_name .. sex). */
export interface KitDetail extends Kit {
  sex: string;
  ancestry_id: string;
  ftdna_kit: string;
  mh_id: string;
  notes: string;
}

export interface Match {
  ged_id: string;
  /** Where the comparison is from: GEDmatch, MyHeritage or 23andMe. */
  site: string;
  first_name: string;
  surname: string;
  suffix: string;
  wikitree_id: string;
  result: string;
  total_cm: string;
  longest_cm: string;
  segments: string;
  x_cm: string;
  /** The date the comparison was first stored (YYYY-MM-DD); for a "no match", when it was checked. */
  checked: string;
}

/** A kit's person's name as shown: given names, surname and suffix (Robert Example Jr). */
export const kitName = (k: { first_name?: string; surname?: string; suffix?: string }) =>
  withSuffix([k.first_name, k.surname].filter(Boolean).join(" "), k.suffix);

/** The sites a kit can be on. "" is one of a few old kits with no site, which can only be deleted. */
export const SITES = ["GEDmatch", "Ancestry", "23andMe", "FTDNA", "MyHeritage"] as const;

/** What each site keeps besides notes (dna-api's SITE_FIELDS). */
export const SITE_FIELDS: Record<string, readonly string[]> = {
  GEDmatch: ["ged_id"],
  Ancestry: ["ancestry_id"],
  "23andMe": ["y_haplogroup", "mt_haplogroup"],
  FTDNA: ["ftdna_kit", "y_haplogroup", "mt_haplogroup"],
  MyHeritage: ["mh_id"],
  "": [],
};

export const siteLabel = (site: string) => site || "site not recorded";

/** The tags in a kit row's `tags` cell (dna-api joins list values with ';'). */
export const splitTags = (tags: string) => (tags || "").split(";").filter(Boolean);

/** The sites whose downloads (23andMe: its saved comparison page) give segments, so whose kits
 * can have stored comparisons. */
export const SEGMENT_SITES = ["GEDmatch", "MyHeritage", "23andMe"];
export const hasMatches = (k: { site: string }) => SEGMENT_SITES.includes(k.site);

/** How a kit is named: its GEDmatch number, or its kit_id when it isn't a GEDmatch kit. */
export const kitRef = (k: { ged_id: string; kit_id: string }) => k.ged_id || k.kit_id;

/** Every tag in the database (dna.tags), including any nobody carries any more. Tags are on
 * people. Empty if dna-api can't list them, so the forms still load, just without suggestions. */
export async function kitTags(): Promise<string[]> {
  try {
    return (await api<{ tag: string; people: string }[]>("/tags")).map((t) => t.tag);
  } catch (e) {
    console.error("kitTags: could not list tags from dna-api", e);
    return [];
  }
}

/** A person's kits with every stored field (notes included): by WikiTree ID, so kits on every
 * site are found. */
export async function personKits(wikitreeId: string): Promise<KitDetail[]> {
  const kits = await api<Kit[]>("/kits/all", { query: { wikitree_id: wikitreeId } });
  return Promise.all(kits.map(async (k) => (await api<KitDetail[]>(`/kits/${encodeURIComponent(kitRef(k))}`))[0]));
}

/** Your own tests on a site (kits marked managed): the side a comparison is run from. */
export async function myKits(site: string): Promise<Kit[]> {
  return api<Kit[]>("/kits/all", { query: { site, managed: true } }).catch((e) => {
    console.error("myKits: could not list your own kits from dna-api", e);
    return [];
  });
}

/** The tags someone carries, for the tag menus. */
export async function allTags(): Promise<string[]> {
  const tags = await api<{ tag: string; people: string }[]>("/tags").catch(() => []);
  return tags.filter((t) => Number(t.people) > 0).map((t) => t.tag);
}
