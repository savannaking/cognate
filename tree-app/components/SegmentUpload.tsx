"use client";

import { useState } from "react";

interface Result {
  site: string;
  first_kit: string;
  kits?: string[];
  names?: string[];
  pairs: { pair: string; action: string; segments?: number; new?: number; total_cm?: number; checked?: string }[];
  summary: string;
  message: string;
  dry_run?: boolean;
}

interface MyKit {
  kit: string;
  who: string;
  site?: string;
}

/** Pick a segment download (GEDmatch or MyHeritage, or a saved 23andMe comparison page) and the
 * kits it is about; check, then import.
 * A MyHeritage file names its two people, so its kits are read off the file and nothing need be
 * typed; the kit boxes are used where a name isn't recognised (a tester whose name isn't
 * recorded yet). Opened from a kit (`match`), the page is that kit's MyHeritage download: the
 * match's kit is fixed and the GEDmatch kit list is left out. A MyHeritage match page with no
 * shared segments has nothing to download: "No match" records the pair as checked and sharing
 * nothing (dated), in place of a file, so it stops showing as a download to do. */
export default function SegmentUpload({ defaultKits = "", myKits = [], match = null, defaultMine = "" }:
  { defaultKits?: string; myKits?: MyKit[]; match?: MyKit | null; defaultMine?: string }) {
  const [kits, setKits] = useState(defaultKits);
  const [mine, setMine] = useState(defaultMine);
  const [other, setOther] = useState(match?.kit ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<{ title: string; detail: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [noMatch, setNoMatch] = useState(false);

  async function recordNoMatch() {
    setBusy(true); setError(null);
    try {
      const q = new URLSearchParams({ mine, match: other.trim() });
      const r = await fetch(`/api/segments/no-match?${q}`, { method: "POST" });
      const data = await r.json();
      if (!r.ok) { setError(data); setResult(null); } else setResult(data);
    } finally {
      setBusy(false);
    }
  }

  async function send(dryRun: boolean) {
    if (!file) return;
    setBusy(true); setError(null);
    try {
      const q = new URLSearchParams({ dry_run: String(dryRun) });
      if (kits.trim() && !match) q.set("kits", kits);
      if (mine) q.set("mine", mine);
      if (other.trim()) q.set("match", other.trim());
      const r = await fetch(`/api/segments?${q}`, {
        method: "POST", body: await file.text(), headers: { "content-type": "text/csv" },
      });
      const data = await r.json();
      if (!r.ok) { setError(data); setResult(null); } else setResult(data);
    } finally {
      setBusy(false);
    }
  }

  const checked = result?.dry_run;
  const saved = result && !result.dry_run;

  return (
    <div className="upload">
      <label className="checkbox">
        <input type="checkbox" checked={noMatch}
          onChange={(e) => { setNoMatch(e.target.checked); setResult(null); setError(null); }} />
        No match: the MyHeritage match page has no shared segments to download
      </label>
      {!noMatch && <label>{match ? <>Segment file from {match.site || "MyHeritage"} (&quot;Shared DNA segments of …&quot;)</>
        : <>Segment file from GEDmatch (csvsegmatch_.csv) or MyHeritage (&quot;Shared DNA segments of …&quot;), or a saved 23andMe comparison page (.mhtml)</>}
        <input type="file" accept=".csv,text/csv,.mhtml,.mht,.html,.htm" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} />
      </label>}
      {!match && !noMatch && (
        <label>Kit list, for a GEDmatch file: as entered there, first kit first
          <textarea rows={3} value={kits} onChange={(e) => { setKits(e.target.value); setResult(null); }}
            placeholder="A100001,B200002,C300003" />
        </label>
      )}
      <fieldset className="mh-kits">
        <legend>{noMatch ? <>The MyHeritage pair checked</>
          : match ? <>Kits, where the file&apos;s names aren&apos;t recognised</>
          : <>A MyHeritage file or 23andMe page: only if its names aren&apos;t recognised</>}</legend>
        <label>Your test it came from
          <select value={mine} onChange={(e) => { setMine(e.target.value); setResult(null); }}>
            <option value="">{noMatch ? "choose your test" : "read from the file"}</option>
            {myKits.filter((m) => !noMatch || m.site !== "23andMe")
              .map((m) => <option key={m.kit} value={m.kit}>{m.kit} · {m.who}{m.site ? ` (${m.site})` : ""}</option>)}
          </select>
        </label>
        {match ? (
          <label>The match&apos;s kit
            <input value={`${match.kit}${match.who ? ` · ${match.who}` : ""}`} readOnly />
          </label>
        ) : (
          <label>The match&apos;s kit
            <input value={other} onChange={(e) => { setOther(e.target.value); setResult(null); }}
              placeholder="their kit_id, e.g. 298" />
          </label>
        )}
      </fieldset>
      {noMatch ? (
        <div className="actions">
          <button type="button" disabled={!mine || !other.trim() || busy || !!result} onClick={recordNoMatch}>
            Record no match
          </button>
        </div>
      ) : (
        <div className="actions">
          <button type="button" disabled={!file || busy} onClick={() => send(true)}>Check</button>
          <button type="button" disabled={!checked || busy} onClick={() => send(false)}>Import</button>
        </div>
      )}
      {error && <div className="problem" role="alert"><strong>{error.title}</strong><div className="pre">{error.detail}</div></div>}
      {result && (
        <>
          <div className={saved ? "ok" : "note"} role="status">{result.message}</div>
          {result.names && result.names.length > 0 &&
            <p className="help">The file is {result.names.join(" and ")}, on {result.site}
              {result.kits && result.kits.length > 0 && ` — kits ${result.kits.join(" and ")}`}.</p>}
          <table className="results narrow">
            <thead><tr><th>Pair</th><th>What happens</th>{noMatch
              ? <th>Checked</th> : <><th>Segments</th><th>New</th><th>cM</th></>}</tr></thead>
            <tbody>
              {result.pairs.map((p) => (
                <tr key={p.pair}>
                  <td>{p.pair}</td><td>{p.action}</td>{noMatch ? <td>{p.checked ?? ""}</td>
                    : <><td>{p.segments ?? ""}</td><td>{p.new ?? ""}</td><td>{p.total_cm ?? ""}</td></>}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
