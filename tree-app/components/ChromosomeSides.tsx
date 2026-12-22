"use client";

import { useEffect, useRef, useState } from "react";
import { CENTROMERE, chrName, LENGTH } from "@/lib/genome";

/** A row from chromosomeSides: one stretch of this tester's DNA, on one copy, from one parent. */
export interface SideRow {
  chromosome: string;
  start_pos: string;
  end_pos: string;
  side: string;
  name: string;
  copy: string;
  reference: string;
  segments: string;
  cm: string;
  conflict: string;
}

interface Span {
  chr: number; start: number; end: number; side: string; name: string; copy: string;
  segments: number; cm: number; conflict: string;
}

const LANE = 16;
const BAR = 18;
const MB = 1_000_000;
const AUTOSOMES = Array.from({ length: 22 }, (_, i) => i + 1);
const COPIES = ["transmitted", "untransmitted"];
const fmt = (n: number) => n.toLocaleString();

export default function ChromosomeSides({ rows, child }: { rows: SideRow[]; child: string }) {
  const spans: Span[] = rows.map((r) => ({
    chr: Number(r.chromosome), start: Number(r.start_pos), end: Number(r.end_pos),
    side: r.side, name: r.name || r.side, copy: r.copy, segments: Number(r.segments),
    cm: Number(r.cm), conflict: r.conflict,
  }));
  // whichever parent appears first keeps the first colour, so the two sides stay apart
  const sides = [...new Set(spans.map((s) => s.side))];
  const maxLen = Math.max(...AUTOSOMES.map((c) => LENGTH[c]));

  const [tip, setTip] = useState<{ span: Span; x: number; y: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(480, e.contentRect.width)));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const labelW = Math.min(170, Math.round(width * 0.2));
  const plotW = width - labelW - 8;
  const x = (pos: number) => labelW + (pos / maxLen) * plotW;
  const tone = (s: Span) => `side-${Math.max(0, sides.indexOf(s.side)) % 2}`;

  return (
    <div className="painter">
      <div className="paint-summary">
        <span className="paint-legend small">
          {sides.map((w, i) => (
            <span key={w}><i className={`sw side-${i % 2}`} />
              {spans.find((s) => s.side === w)?.name || w}</span>
          ))}
          <span><i className="sw side-clash" />conflicting</span>
        </span>
      </div>
      <p className="help">
        Each chromosome has two copies. The top row is the one {child || "a tested child"} inherited,
        the bottom row the one they did not. A stretch is coloured by the parent it came through.
        Where a parent&apos;s colour moves between the rows along a chromosome, that is a crossover
        in the meiosis that made {child || "the child"}.
      </p>

      <div ref={box} className="paint-plot" onMouseLeave={() => setTip(null)}>
        {AUTOSOMES.map((c) => {
          const here = spans.filter((s) => s.chr === c);
          if (here.length === 0) return null;
          const [c0, c1] = CENTROMERE[c];
          return (
            <svg key={c} width={width} height={BAR + COPIES.length * LANE + 8}
                 className="paint-chr" role="group" aria-label={`Chromosome ${chrName(c)}`}>
              <text x={0} y={BAR - 5} className="chr-name">Chr {chrName(c)}</text>
              <rect x={x(0)} y={4} width={x(LENGTH[c]) - x(0)} height={8} rx={4} className="chr-body" />
              <rect x={x(c0)} y={4} width={x(c1) - x(c0)} height={8} className="chr-cen" />
              {COPIES.map((copy, i) => {
                const y = BAR + i * LANE;
                return (
                  <g key={copy}>
                    <text x={0} y={y + 11} className="lane-name">
                      {copy === "transmitted" ? "passed on" : "not passed on"}
                    </text>
                    <rect x={x(0)} y={y + 3} width={x(LENGTH[c]) - x(0)} height={LANE - 6} rx={2}
                          className="bar lane-track" />
                    {here.filter((s) => s.copy === copy).map((s, n) => (
                      <g key={`${s.start}-${s.side}-${n}`} className="seg" tabIndex={0}
                         aria-label={`${s.name}, chromosome ${c}, ${s.cm} cM`}
                         onMouseEnter={(e) => setTip({ span: s, x: e.clientX, y: e.clientY })}
                         onMouseMove={(e) => setTip({ span: s, x: e.clientX, y: e.clientY })}
                         onMouseLeave={() => setTip(null)}
                         onFocus={(e) => {
                           const r = e.currentTarget.getBoundingClientRect();
                           setTip({ span: s, x: r.right, y: r.top });
                         }}
                         onBlur={() => setTip(null)}>
                        <rect x={x(s.start)} y={y} width={Math.max(3, x(s.end) - x(s.start))}
                              height={LANE} className="hit" />
                        <rect x={x(s.start)} y={y + 3} width={Math.max(3, x(s.end) - x(s.start))}
                              height={LANE - 6} rx={2}
                              className={`bar ${s.conflict ? "side-clash" : tone(s)}`} />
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
          <strong>{tip.span.cm} cM</strong>
          <div>through {tip.span.name}</div>
          <div className="muted">
            Chr {tip.span.chr}: {fmt(tip.span.start)}–{fmt(tip.span.end)}{" "}
            ({((tip.span.end - tip.span.start) / MB).toFixed(1)} Mb)
          </div>
          <div className="muted">
            {tip.span.copy === "transmitted" ? "on the copy passed on" : "on the copy not passed on"}
            {" · "}{tip.span.segments} segment{tip.span.segments === 1 ? "" : "s"}
          </div>
          {tip.span.conflict && (
            <div className="muted">
              a stretch over this one says {tip.span.conflict === "both copies"
                ? "the same parent on the other copy" : tip.span.conflict}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
