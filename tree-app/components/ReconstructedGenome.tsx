"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { CENTROMERE, chrName, LENGTH } from "@/lib/genome";

/** A row from getReconstruction: one stretch assigned to this ancestor, and where it came from. */
export interface AssignedRow {
  ancestor: string;
  chromosome: string;
  start_pos: string;
  end_pos: string;
  cm: string;
  method: string;
  confidence: string;
  lines: string;
  base_kit: string;
  match_kit: string;
  match_person: string;
  site: string;
}

interface Seg {
  lane: string; chr: number; start: number; end: number; cm: number;
  method: string; confidence: string; lines: string;
  baseKit: string; matchKit: string; matchPerson: string; site: string;
}

const LANE = 14;
const BAR = 18;
const MB = 1_000_000;
const AUTOSOMES = Array.from({ length: 22 }, (_, i) => i + 1);
const fmt = (n: number) => n.toLocaleString();

function clip(s: string, width: number) {
  const max = Math.max(4, Math.floor(width / 7));
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

export default function ReconstructedGenome({ rows, names }: {
  rows: AssignedRow[]; names: Record<string, string>;
}) {
  const segs: Seg[] = rows.map((r) => ({
    lane: r.match_person || r.match_kit,
    chr: Number(r.chromosome), start: Number(r.start_pos), end: Number(r.end_pos),
    cm: Number(r.cm), method: r.method, confidence: r.confidence, lines: r.lines,
    baseKit: r.base_kit, matchKit: r.match_kit, matchPerson: r.match_person, site: r.site,
  }));
  const lanes = [...new Set(segs.map((s) => s.lane))];
  const maxLen = Math.max(...AUTOSOMES.map((c) => LENGTH[c]));

  const [tip, setTip] = useState<{ seg: Seg; x: number; y: number } | null>(null);
  const [lit, setLit] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(480, e.contentRect.width)));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const labelW = Math.min(230, Math.round(width * 0.28));
  const plotW = width - labelW - 8;
  const x = (pos: number) => labelW + (pos / maxLen) * plotW;
  const label = (lane: string) => names[lane] || lane;

  return (
    <div className="painter">
      <div className="paint-summary">
        <span className="paint-legend small">
          <span><i className="sw rc-conf" />confirmed</span>
          <span><i className="sw rc-prov" />provisional</span>
        </span>
      </div>
      <p className="help">
        One row per match the DNA was seen in. Hover a segment for who it came from and how it
        was assigned. A confirmed stretch was put there by a tested ancestor, or by two lines of
        descent agreeing; a provisional one rests on a single match&apos;s tree.
      </p>

      <div ref={box} className="paint-plot" onMouseLeave={() => { setTip(null); setLit(null); }}>
        {AUTOSOMES.map((c) => {
          const here = segs.filter((s) => s.chr === c);
          if (here.length === 0) return null;
          const shown = lanes.filter((g) => here.some((s) => s.lane === g));
          const h = BAR + shown.length * LANE + 8;
          const [c0, c1] = CENTROMERE[c];
          return (
            <svg key={c} width={width} height={h} className="paint-chr" role="group"
                 aria-label={`Chromosome ${chrName(c)}`}>
              <text x={0} y={BAR - 5} className="chr-name">Chr {chrName(c)}</text>
              <rect x={x(0)} y={4} width={x(LENGTH[c]) - x(0)} height={8} rx={4} className="chr-body" />
              <rect x={x(c0)} y={4} width={x(c1) - x(c0)} height={8} className="chr-cen" />
              {shown.map((g, i) => {
                const y = BAR + i * LANE;
                return (
                  <g key={g} className={lit && lit !== g ? "dim" : ""}>
                    <text x={0} y={y + 10} className="lane-name">{clip(label(g), labelW)}</text>
                    {here.filter((s) => s.lane === g).map((s, n) => (
                      // one stretch can be here through two of the tester's kits, or two sites
                      <g key={`${s.start}-${s.baseKit}-${n}`} className="seg" tabIndex={0}
                         aria-label={`${label(g)}, chromosome ${c}, ${s.cm} cM, ${s.confidence}`}
                         onMouseEnter={(e) => { setLit(g); setTip({ seg: s, x: e.clientX, y: e.clientY }); }}
                         onMouseMove={(e) => setTip({ seg: s, x: e.clientX, y: e.clientY })}
                         onMouseLeave={() => { setLit(null); setTip(null); }}
                         onFocus={(e) => {
                           const r = e.currentTarget.getBoundingClientRect();
                           setTip({ seg: s, x: r.right, y: r.top });
                         }}
                         onBlur={() => setTip(null)}>
                        <rect x={x(s.start)} y={y} width={Math.max(3, x(s.end) - x(s.start))}
                              height={LANE} className="hit" />
                        <rect x={x(s.start)} y={y + 2} width={Math.max(3, x(s.end) - x(s.start))}
                              height={LANE - 4} rx={2}
                              className={`bar ${s.confidence === "confirmed" ? "rc-conf" : "rc-prov"}`} />
                      </g>
                    ))}
                  </g>
                );
              })}
            </svg>
          );
        })}
      </div>

      {tip && (
        <div className="paint-tip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
          <strong>{tip.seg.cm} cM</strong>
          <div>
            from {label(tip.seg.lane)}
            {tip.seg.matchPerson && <span className="muted"> · {tip.seg.matchPerson}</span>}
          </div>
          <div className="muted">
            Chr {tip.seg.chr}: {fmt(tip.seg.start)}–{fmt(tip.seg.end)}{" "}
            ({((tip.seg.end - tip.seg.start) / MB).toFixed(1)} Mb)
          </div>
          <div className="muted">{tip.seg.site}: kits {tip.seg.baseKit} and {tip.seg.matchKit}</div>
          <div className="muted">
            {tip.seg.method === "parent"
              ? "assigned by a tested ancestor on the path"
              : `assigned by the one line they share${tip.seg.lines ? `, ${tip.seg.lines} branch${tip.seg.lines === "1" ? "" : "es"} of descent` : ""}`}
            {" · "}{tip.seg.confidence}
          </div>
        </div>
      )}

      {lanes.length > 0 && (
        <p className="small muted">
          Built from {lanes.length} match{lanes.length === 1 ? "" : "es"}:{" "}
          {lanes.map((g, i) => (
            <span key={g}>
              {i > 0 && ", "}
              {/^.+-\d+$/.test(g)
                ? <Link href={`/person/${encodeURIComponent(g)}`}>{label(g)}</Link>
                : label(g)}
            </span>
          ))}
          .
        </p>
      )}
    </div>
  );
}
