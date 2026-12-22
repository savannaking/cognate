"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, useTransition } from "react";
import { kitName } from "@/lib/kits";
import { CENTROMERE, CHROMOSOMES, chrName, LENGTH, parseChromosomes } from "@/lib/genome";

/** A row from paintSegments: a segment, or a kit with nothing to paint (blank positions).
 *  site and base_kit are the painted pair's (blank on the others). */
export interface PaintRow {
  ged_id: string; kit_id: string; first_name: string; surname: string; suffix: string; wikitree_id: string;
  result: string; chromosome: string; start_pos: string; end_pos: string; cm: string; snps: string;
  site: string; base_kit: string;
}

export interface View { base: string; tags: string[]; kits: string; chr: string; minCm: string }

/** A row from segmentSides: which copy of a chromosome one shared segment sits on. */
export interface SideRow {
  chromosome: string; start_pos: string; end_pos: string; cm: string;
  match: string; name: string; kit: string; site: string;
  cluster: string; side: string; side_name: string; strength: string;
  firm_links: string; soft_links: string;
}

interface KitOption { ref: string; name: string; wikitree_id: string; site: string }
interface PersonOption { id: string; name: string }

/** ged: the other kit's ref (GEDmatch # or kit_id); base: the base's kit in the pair;
 *  who: the match's WikiTree ID, which is what the sides are worked out per person. */
interface Seg { ged: string; base: string; who: string; site: string; chr: number; start: number; end: number; cm: number; snps: string }

const rowRef = (r: { ged_id: string; kit_id: string }) => r.ged_id || r.kit_id;

const LANE = 14;          // lane pitch; the segment bar is LANE - 4
const BAR = 18;           // the chromosome outline row
const MB = 1_000_000;

const bucket = (cm: number) => (cm < 15 ? 1 : cm < 30 ? 2 : 3);
const fmt = (n: number) => n.toLocaleString();
const splitKits = (s: string) => s.split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);

export default function ChromosomePainter({ rows, kits, people, tags, view, sides = [], failed = false }: {
  rows: PaintRow[]; kits: KitOption[]; people: PersonOption[]; tags: string[]; view: View;
  sides?: SideRow[]; failed?: boolean;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function go(next: Partial<View>) {
    const v = { ...view, ...next };
    const q = new URLSearchParams();
    if (v.base) q.set("base", v.base);
    for (const t of v.tags) q.append("tag", t);
    if (v.kits) q.set("kits", v.kits);
    if (v.chr) q.set("chr", v.chr);
    if (v.minCm && v.minCm !== "7") q.set("min_cm", v.minCm);
    startTransition(() => router.push(`/dna/paint?${q}`, { scroll: false }));
  }

  // ---- the data ------------------------------------------------------------------------------
  const names = useMemo(() => {
    const m = new Map<string, string>();
    for (const r of rows) m.set(rowRef(r), kitName(r));
    return m;
  }, [rows]);
  const segs: Seg[] = useMemo(() => rows.filter((r) => r.result === "segments").map((r) => ({
    ged: rowRef(r), base: r.base_kit, who: r.wikitree_id, site: r.site, chr: Number(r.chromosome),
    start: Number(r.start_pos), end: Number(r.end_pos), cm: Number(r.cm), snps: r.snps,
  })), [rows]);

  // ---- which copy each segment sits on -------------------------------------------------------
  // segmentSides is worked out per person and per segment as stored; a painted bar can be two
  // sites' readings merged, so a side row is its own when it is the same person and overlaps.
  // the side is the more useful thing to see, so it is the default wherever there is one to
  // show; with nothing sorted yet it would paint every bar grey, so size colouring stands.
  // Once the button is pressed that choice holds, including for the next person looked at.
  const [prefer, setPrefer] = useState<boolean | null>(null);
  const bySide = prefer ?? sides.length > 0;
  const sideOf = (s: Seg) => (!s.who ? undefined : sides.find((r) =>
    r.match.toLowerCase() === s.who.toLowerCase() && Number(r.chromosome) === s.chr
    && Math.min(Number(r.end_pos), s.end) > Math.max(Number(r.start_pos), s.start)));
  // whichever parent is seen first keeps the first colour, as on the chromosomes-by-side page
  const parents = useMemo(() => [...new Set(sides.map((r) => r.side).filter(Boolean))], [sides]);
  const sideClass = (s: Seg) => {
    const got = sideOf(s);
    if (!got) return "side-none";
    if (!got.side) return "side-none";
    return `side-${Math.max(0, parents.indexOf(got.side)) % 2}`;
  };
  const sideName = (r: SideRow) => r.side_name || r.side;
  const order = useMemo(() => [...new Set(segs.map((s) => s.ged))], [segs]);   // most shared first
  const blank = rows.filter((r) => r.result !== "segments");
  const chosen = parseChromosomes(view.chr);
  const shownChrs = chosen.length ? chosen : CHROMOSOMES;
  const maxLen = Math.max(...shownChrs.map((c) => LENGTH[c]));

  // ---- highlighting --------------------------------------------------------------------------
  const [hoverKit, setHoverKit] = useState<string | null>(null);
  const [pinned, setPinned] = useState<Set<string>>(new Set());
  const [tip, setTip] = useState<{ seg: Seg; x: number; y: number } | null>(null);
  useEffect(() => { setPinned(new Set()); setTip(null); }, [rows]);
  const lit = new Set([...pinned, ...(hoverKit ? [hoverKit] : [])]);
  const dim = (ged: string) => lit.size > 0 && !lit.has(ged);
  const togglePin = (ged: string) => setPinned((p) => {
    const n = new Set(p);
    if (n.has(ged)) n.delete(ged); else n.add(ged);
    return n;
  });

  // ---- size ----------------------------------------------------------------------------------
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(480, e.contentRect.width)));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, [view.base]);
  const labelW = Math.min(230, Math.round(width * 0.28));
  const plotW = width - labelW - 8;
  const x = (pos: number) => labelW + (pos / maxLen) * plotW;

  const totalCm = segs.filter((s) => s.chr !== 23).reduce((t, s) => t + s.cm, 0);
  const basePerson = people.find((p) => p.id.toLowerCase() === view.base.toLowerCase());
  const baseKit = kits.find((k) => k.ref === view.base);
  const baseName = basePerson?.name ?? baseKit?.name;
  const pairOf = new Map(segs.map((s) => [s.ged, s.base]));
  const pairLink = (g: string) => `/dna/kit/${pairOf.get(g) || view.base}/${g}`;
  const chosenKits = splitKits(view.kits);
  const [adding, setAdding] = useState("");

  function addKit(raw: string) {
    const v = raw.trim();
    if (!v) return;
    const hit = kits.find((k) => k.ref === v.toUpperCase());
    const id = hit ? hit.ref : v;
    if (!chosenKits.some((k) => k.toLowerCase() === id.toLowerCase())) go({ kits: [...chosenKits, id].join(",") });
    setAdding("");
  }

  function toggleChr(c: number) {
    const cur = chosen;
    const next = cur.includes(c) ? cur.filter((x) => x !== c) : [...cur, c].sort((a, b) => a - b);
    go({ chr: next.map(chrName).join(",") });
  }

  const kitLabel = (id: string) => {
    const k = kits.find((o) => o.ref === id.toUpperCase() || (o.wikitree_id && o.wikitree_id.toLowerCase() === id.toLowerCase()));
    return k ? `${k.name || k.ref} · ${k.ref}` : id;
  };

  // ---- render --------------------------------------------------------------------------------
  return (
    <div className={`painter${pending ? " pending" : ""}`}>
      <div className="paint-controls">
        <label>Person
          <select value={basePerson?.id ?? view.base} onChange={(e) => go({ base: e.target.value })}>
            <option value="">choose a person</option>
            {view.base && !basePerson && (
              <option value={view.base}>{baseKit ? `${baseKit.name || baseKit.ref} · kit ${baseKit.ref} only` : view.base}</option>
            )}
            {people.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}
          </select>
        </label>

        <div className="paint-field">
          <span className="paint-label">Compared with</span>
          <div className="chips">
            {tags.map((t) => {
              const on = view.tags.some((x) => x.toLowerCase() === t.toLowerCase());
              return (
                <button key={t} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on}
                  onClick={() => go({ tags: on ? view.tags.filter((x) => x.toLowerCase() !== t.toLowerCase()) : [...view.tags, t] })}>
                  {t}
                </button>
              );
            })}
            {chosenKits.map((k) => (
              <span key={k} className="chip on">
                {kitLabel(k)}
                <button type="button" className="chip-x" aria-label={`Remove ${k}`}
                  onClick={() => go({ kits: chosenKits.filter((x) => x !== k).join(",") })}>×</button>
              </span>
            ))}
            <input list="paint-kits" className="chip-add" value={adding} placeholder="+ kit or WikiTree ID"
              onChange={(e) => {
                setAdding(e.target.value);
                if (kits.some((k) => k.ref === e.target.value)) addKit(e.target.value);
              }}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addKit(adding); } }} />
            <datalist id="paint-kits">
              {kits.map((k) => <option key={k.ref} value={k.ref}>{`${k.name} (${k.site})`}</option>)}
            </datalist>
          </div>
          {view.tags.length === 0 && chosenKits.length === 0 && (
            <span className="help">Nothing chosen: everyone {basePerson ? "this person was" : "the kit was"} compared with, on any site.</span>
          )}
        </div>

        <label className="paint-mincm">Smallest segment (cM)
          <input type="number" min={0} step={1} defaultValue={view.minCm} key={view.minCm}
            onBlur={(e) => e.target.value !== view.minCm && go({ minCm: e.target.value || "7" })}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
        </label>

        <div className="paint-field">
          <span className="paint-label">Chromosomes</span>
          <div className="chips">
            <button type="button" className={`chip${chosen.length === 0 ? " on" : ""}`} aria-pressed={chosen.length === 0}
              onClick={() => go({ chr: "" })}>All</button>
            {CHROMOSOMES.map((c) => (
              <button key={c} type="button" className={`chip num${chosen.includes(c) ? " on" : ""}`}
                aria-pressed={chosen.includes(c)} onClick={() => toggleChr(c)}>{chrName(c)}</button>
            ))}
          </div>
        </div>
      </div>

      {!view.base && <p className="note">Choose a person: everyone else is painted by what they share with them, from all of their kits.</p>}

      {view.base && !failed && (
        <>
          <div className="paint-summary">
            <span className="muted small">
              {order.length} {order.length === 1 ? "person" : "people"} painted against {baseName ? `${baseName} (${view.base})` : view.base},
              {" "}{segs.length} segment{segs.length === 1 ? "" : "s"}, {totalCm.toFixed(1)} cM on the autosomes shown
              {pending && " · updating…"}
            </span>
            <span className="paint-legend small">
              {bySide ? (
                <>
                  {parents.map((w, i) => (
                    <span key={w}><i className={`sw side-${i % 2}`} />
                      {sideName(sides.find((r) => r.side === w)!)}</span>
                  ))}
                  <span><i className="sw side-none" />no side yet</span>
                </>
              ) : (
                <>
                  <span><i className="sw s1" />under 15 cM</span>
                  <span><i className="sw s2" />15–30</span>
                  <span><i className="sw s3" />30 and up</span>
                </>
              )}
              {sides.length > 0 && (
                <button type="button" className="chip" aria-pressed={bySide}
                  onClick={() => setPrefer(!bySide)}>
                  {bySide ? "Colour by size" : "Colour by side"}
                </button>
              )}
            </span>
          </div>
          {pinned.size > 0 && (
            <div className="actions">
              <span className="small muted">Highlighted: {[...pinned].map((g) => names.get(g) || g).join(", ")}</span>
              <button type="button" className="secondary small-button"
                onClick={() => go({ tags: [], kits: [...pinned].join(",") })}>Show only these</button>
              <button type="button" className="secondary small-button" onClick={() => setPinned(new Set())}>Clear</button>
            </div>
          )}
          <p className="help">One row per person: where two people have been compared on more than one site, the comparison with the most segments is shown. Hover a segment for its details and click it for every segment the pair shares. Click a name to keep that person highlighted on every chromosome.</p>

          <div ref={box} className="paint-plot" onMouseLeave={() => { setTip(null); setHoverKit(null); }}>
            <Scale x={x} maxLen={maxLen} width={width} />
            {shownChrs.map((c) => {
              const here = segs.filter((s) => s.chr === c);
              const lanes = order.filter((g) => here.some((s) => s.ged === g));
              const h = BAR + Math.max(1, lanes.length) * LANE + 8;
              const [c0, c1] = CENTROMERE[c];
              const guide = tip && tip.seg.chr === c ? tip.seg : null;
              return (
                <svg key={c} width={width} height={h} className="paint-chr" role="group" aria-label={`Chromosome ${chrName(c)}`}>
                  {Array.from({ length: Math.floor(LENGTH[c] / (25 * MB)) }, (_, i) => (i + 1) * 25 * MB).map((p) => (
                    <line key={p} x1={x(p)} x2={x(p)} y1={BAR - 2} y2={h - 6} className="grid" />
                  ))}
                  <text x={0} y={BAR - 5} className="chr-name">Chr {chrName(c)}</text>
                  <rect x={x(0)} y={4} width={x(LENGTH[c]) - x(0)} height={8} rx={4} className="chr-body" />
                  <rect x={x(c0)} y={4} width={x(c1) - x(c0)} height={8} className="chr-cen" />
                  {lanes.length === 0 && (
                    <text x={x(0)} y={BAR + 10} className="none">nothing shared here</text>
                  )}
                  {lanes.map((g, i) => {
                    const y = BAR + i * LANE;
                    return (
                      <g key={g} className={dim(g) ? "dim" : ""}>
                        <text x={0} y={y + 10} className={`lane-name${pinned.has(g) ? " pinned" : ""}`}
                          onMouseEnter={() => setHoverKit(g)} onMouseLeave={() => setHoverKit(null)}
                          onClick={() => togglePin(g)}>
                          <title>{`${names.get(g) || g} (${g}): click to highlight`}</title>
                          {clip(names.get(g) || g, labelW)}
                        </text>
                        {here.filter((s) => s.ged === g).map((s) => (
                          <g key={s.start} className="seg" tabIndex={0} role="link"
                            aria-label={`${names.get(g) || g}, chromosome ${chrName(c)}, ${s.cm} cM`}
                            onMouseEnter={(e) => { setHoverKit(g); setTip({ seg: s, x: e.clientX, y: e.clientY }); }}
                            onMouseMove={(e) => setTip({ seg: s, x: e.clientX, y: e.clientY })}
                            onMouseLeave={() => { setHoverKit(null); setTip(null); }}
                            onFocus={(e) => { const r = e.currentTarget.getBoundingClientRect(); setTip({ seg: s, x: r.right, y: r.top }); }}
                            onBlur={() => setTip(null)}
                            onClick={() => router.push(pairLink(g))}
                            onKeyDown={(e) => { if (e.key === "Enter") router.push(pairLink(g)); }}>
                            <rect x={x(s.start)} y={y} width={Math.max(3, x(s.end) - x(s.start))} height={LANE} className="hit" />
                            <rect x={x(s.start)} y={y + 2} width={Math.max(3, x(s.end) - x(s.start))} height={LANE - 4}
                              rx={2} className={`bar ${bySide ? sideClass(s) : `s${bucket(s.cm)}`}`} />
                          </g>
                        ))}
                      </g>
                    );
                  })}
                  {guide && [guide.start, guide.end].map((p) => (
                    <line key={p} x1={x(p)} x2={x(p)} y1={2} y2={h - 2} className="guide" />
                  ))}
                </svg>
              );
            })}
          </div>

          {tip && (
            <div className="paint-tip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
              <strong>{tip.seg.cm} cM</strong>
              <div>{names.get(tip.seg.ged) || tip.seg.ged} <span className="muted">· {tip.seg.ged}</span></div>
              {tip.seg.site && <div className="muted">{tip.seg.site}: kits {tip.seg.base} and {tip.seg.ged}</div>}
              <div className="muted">Chr {chrName(tip.seg.chr)}: {fmt(tip.seg.start)}–{fmt(tip.seg.end)} ({((tip.seg.end - tip.seg.start) / MB).toFixed(1)} Mb)</div>
              {tip.seg.snps && <div className="muted">{fmt(Number(tip.seg.snps))} SNPs</div>}
              {(() => {
                const got = sideOf(tip.seg);
                if (!got) return null;
                const links = `${got.firm_links} no-match, ${got.soft_links} shared`;
                return got.side
                  ? <div className="muted">through {sideName(got)} · copy {got.cluster || "?"} ·{" "}
                      {got.strength === "firm" ? "no-match evidence" : "leans on a shared stretch"}{" "}
                      ({links})</div>
                  : <div className="muted">copy {got.cluster}, no side yet ({links})</div>;
              })()}
            </div>
          )}

          {blank.length > 0 && (
            <>
              <h2>Not painted ({blank.length})</h2>
              <ul className="paint-blank">
                {groupBy(blank, (r) => r.result).map(([result, rs]) => (
                  <li key={result}><span className="muted">{result}:</span>{" "}
                    {rs.map((r, i) => (
                      <span key={r.kit_id}>{i > 0 && ", "}
                        <Link href={`/dna/kit/${rowRef(r)}`}>{kitName(r) || rowRef(r)}</Link>
                        <span className="muted small"> {r.ged_id || `kit ${r.kit_id}`}</span>
                      </span>
                    ))}
                  </li>
                ))}
              </ul>
            </>
          )}

          {segs.length > 0 && (
            <details className="edit-box">
              <summary>Segments as a table ({segs.length})</summary>
              <div className="table-wrap">
                <table className="results">
                  <thead><tr><th>Kit</th><th>Name</th><th>Chr</th><th>Start</th><th>End</th><th>cM</th><th>SNPs</th></tr></thead>
                  <tbody>
                    {[...segs].sort((a, b) => a.chr - b.chr || a.start - b.start).map((s) => (
                      <tr key={`${s.ged}-${s.chr}-${s.start}`}>
                        <td><Link href={pairLink(s.ged)}>{s.ged}</Link></td>
                        <td>{names.get(s.ged)}</td>
                        <td>{chrName(s.chr)}</td>
                        <td>{fmt(s.start)}</td>
                        <td>{fmt(s.end)}</td>
                        <td>{s.cm}</td>
                        <td>{s.snps}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </>
      )}
    </div>
  );
}

/** The position scale above the chromosomes: a label every 50 Mb. */
function Scale({ x, maxLen, width }: { x: (p: number) => number; maxLen: number; width: number }) {
  const step = maxLen > 120 * MB ? 50 * MB : 25 * MB;
  const ticks = Array.from({ length: Math.floor(maxLen / step) + 1 }, (_, i) => i * step);
  return (
    <svg width={width} height={18} className="paint-scale" aria-hidden>
      {ticks.map((p) => (
        <text key={p} x={x(p)} y={12} textAnchor={p === 0 ? "start" : "middle"}>{p === 0 ? "0" : `${p / MB} Mb`}</text>
      ))}
    </svg>
  );
}

/** A name cut to fit the label column (about 6.5px a character at 12px). */
function clip(s: string, w: number) {
  const n = Math.floor((w - 10) / 6.5);
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}

function groupBy<T>(xs: T[], key: (x: T) => string): [string, T[]][] {
  const m = new Map<string, T[]>();
  for (const x of xs) m.set(key(x), [...(m.get(key(x)) ?? []), x]);
  return [...m];
}
