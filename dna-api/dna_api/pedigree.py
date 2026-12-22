"""A pedigree: a person's ancestors to a number of generations, numbered as on an Ahnentafel
(1 = the person, 2n = the father of n, 2n + 1 = the mother of n). In an endogamous tree the
same ancestor can fill several places; each place gets its own row, and `places` says how many
the person fills in the generations shown (pedigree collapse).
"""
import csv
import io

COLUMNS = ("n", "generation", "wikitree_id", "places", "given_names", "last_name_birth", "suffix", "sex",
           "birth_date", "death_date", "birth_place", "is_living", "ged_ids")


def walk(parents: dict[str, tuple[str, str]], root: str, generations: int) -> list[tuple[int, int, str]]:
    """(n, generation, wikitree_id) for every known place, generation 0 being the root.
    `parents` maps a WikiTree ID to its (father, mother), '' where unknown."""
    out, level = [], [(1, root)]
    for gen in range(generations):
        nxt = []
        for n, w in level:
            out.append((n, gen, w))
            f, m = parents.get(w, ("", ""))
            if f:
                nxt.append((2 * n, f))
            if m:
                nxt.append((2 * n + 1, m))
        level = nxt
    return out


def pedigree_csv(places: list[tuple[int, int, str]], details: dict[str, dict],
                 ged_ids: dict[str, list[str]]) -> str:
    count = {}
    for _, _, w in places:
        count[w] = count.get(w, 0) + 1
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(COLUMNS)
    for n, gen, w in places:
        d = details.get(w, {})
        out.writerow([n, gen, w, count[w], d.get("given_names") or "", d.get("last_name_birth") or "",
                      d.get("suffix") or "", d.get("sex") or "", d.get("birth_date") or "", d.get("death_date") or "",
                      d.get("birth_place") or "", "yes" if d.get("is_living") else "no",
                      ";".join(ged_ids.get(w, []))])
    return buf.getvalue()
