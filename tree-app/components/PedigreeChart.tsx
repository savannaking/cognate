"use client";

import Link from "next/link";
import { useState } from "react";
import { withSuffix } from "@/lib/name";

export interface Place {
  n: string;
  generation: string;
  wikitree_id: string;
  places: string;
  given_names: string;
  last_name_birth: string;
  suffix: string;
  sex: string;
  birth_date: string;
  death_date: string;
  birth_place: string;
  is_living: string;
  ged_ids: string;
}

/** A left-to-right pedigree: column g holds generation g, and each place spans the rows of
 *  the ancestors above it, so lines stay aligned. Hovering someone who fills several places
 *  (pedigree collapse) highlights all of them. */
export default function PedigreeChart({ rows, generations }: { rows: Place[]; generations: number }) {
  const [hover, setHover] = useState<string | null>(null);
  const byN = new Map(rows.map((r) => [Number(r.n), r]));
  const lastRows = 2 ** (generations - 1);
  const cells: React.ReactNode[] = [];

  for (let g = 0; g < generations; g++) {
    const span = lastRows / 2 ** g;
    for (let i = 0; i < 2 ** g; i++) {
      const n = 2 ** g + i;
      const r = byN.get(n);
      const style = { gridColumn: g + 1, gridRow: `${i * span + 1} / span ${span}` };
      const compact = g >= 4;
      if (r) {
        const many = Number(r.places) > 1;
        const years = [r.birth_date?.slice(0, 4), r.death_date?.slice(0, 4)].filter(Boolean).join("–");
        cells.push(
          <div key={n} style={style} className="slot">
            <div className={`card ${r.sex || "U"}${compact ? " compact" : ""}${hover === r.wikitree_id ? " hl" : ""}`}
              onMouseEnter={() => many && setHover(r.wikitree_id)} onMouseLeave={() => setHover(null)}>
              <Link href={`/person/${r.wikitree_id}`} className="name">
                {withSuffix(`${r.given_names || "?"} ${r.last_name_birth}`, r.suffix)}
              </Link>
              {many && <span className="collapse" title={`Appears ${r.places} times in this pedigree`}>×{r.places}</span>}
              {r.ged_ids && <span className="kit-badge" title={`Kits: ${r.ged_ids.replaceAll(";", ", ")}`}>DNA</span>}
              {years && <span className="muted small"> {years}</span>}
              {!compact && r.birth_place && <div className="muted small place">{r.birth_place}</div>}
              {g > 0 && !compact && (
                <div className="small"><Link href={`/person/${r.wikitree_id}/tree?g=${generations}`}>↗ tree</Link></div>
              )}
            </div>
          </div>,
        );
      } else if (byN.has(Math.floor(n / 2))) {
        const child = byN.get(Math.floor(n / 2))!;
        const role = n % 2 === 0 ? "father" : "mother";
        cells.push(
          <div key={n} style={style} className="slot">
            <Link className={`card empty${compact ? " compact" : ""}`} href={`/person/new?child=${child.wikitree_id}&role=${role}`}>
              + add {role}
            </Link>
          </div>,
        );
      }
    }
  }

  return (
    <div className="pedigree" style={{ gridTemplateColumns: `repeat(${generations}, minmax(${generations > 6 ? 150 : 180}px, 1fr))`,
      gridTemplateRows: `repeat(${lastRows}, minmax(${generations > 5 ? 30 : 44}px, auto))` }}>
      {cells}
    </div>
  );
}
