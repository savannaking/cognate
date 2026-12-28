"use client";

import { useEffect, useRef, useState } from "react";

interface Hit {
  wikitree_id: string;
  given_names: string;
  last_name_birth: string;
  birth_date: string;
  death_date: string;
  birth_place: string;
}

/** A WikiTree ID field with a search beside it: type "surname [given] [year]" and pick. */
export default function PersonPicker({ name, label, defaultValue = "", placeholder = "WikiTree ID", help, required }: {
  name: string; label: string; defaultValue?: string; placeholder?: string; help?: string; required?: boolean;
}) {
  const [id, setId] = useState(defaultValue);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [busy, setBusy] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => {
    clearTimeout(timer.current);
    if (q.trim().length < 2) { setHits([]); return; }
    timer.current = setTimeout(async () => {
      setBusy(true);
      try {
        const r = await fetch(`/api/people?q=${encodeURIComponent(q)}`);
        const data = await r.json();
        setHits(Array.isArray(data) ? data : []);
      } finally {
        setBusy(false);
      }
    }, 300);
  }, [q]);

  const years = (h: Hit) => [h.birth_date?.slice(0, 4), h.death_date?.slice(0, 4)].filter(Boolean).join("–");

  return (
    <div className="picker">
      <label>{label}
        <input name={name} value={id} onChange={(e) => setId(e.target.value)} placeholder={placeholder} required={required} />
      </label>
      <input className="picker-search" value={q} onChange={(e) => setQ(e.target.value)}
        placeholder="find: surname given year" aria-label={`Find ${label.toLowerCase()}`} />
      {help && <div className="help">{help}</div>}
      {(hits.length > 0 || busy) && (
        <ul className="picker-hits">
          {busy && <li className="muted small">searching…</li>}
          {hits.map((h) => (
            <li key={h.wikitree_id}>
              <button type="button" className="link" onClick={() => { setId(h.wikitree_id); setQ(""); setHits([]); }}>
                {h.given_names} {h.last_name_birth}
              </button>
              <span className="muted small"> {years(h)} {h.birth_place && `· ${h.birth_place}`} · {h.wikitree_id}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
