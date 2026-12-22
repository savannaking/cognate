"use client";

import { useRef, useState } from "react";

const NEW = "__new_tag__";   // the "New tag…" option's value

/** A person's tags as chips: remove with ×, add from a dropdown of the tags already in the
 * database, or make a new one with "New tag…". Submits them as one `;`-separated field. */
export default function TagPicker({ name, defaultValue = "", available }: {
  name: string; defaultValue?: string; available: string[];
}) {
  const [tags, setTags] = useState(() => defaultValue.split(";").map((t) => t.trim()).filter(Boolean));
  const [typing, setTyping] = useState(false);
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);

  const has = (t: string) => tags.some((x) => x.toLowerCase() === t.toLowerCase());
  const add = (t: string) => {
    const label = t.trim();
    if (!label) return;
    // A label typed in another case is the existing tag: labels are unique ignoring case.
    const known = available.find((a) => a.toLowerCase() === label.toLowerCase()) ?? label;
    if (!has(known)) setTags([...tags, known]);
  };
  const finishNew = () => { add(draft); setDraft(""); setTyping(false); };

  return (
    <div className="tag-picker">
      <span className="tag-picker-label">Tags</span>
      <input type="hidden" name={name} value={tags.join(";")} />
      <div className="tag-picker-row">
        {tags.map((t) => (
          <span key={t} className="tag">
            {t}
            <button type="button" className="tag-remove" aria-label={`Remove tag ${t}`}
              onClick={() => setTags(tags.filter((x) => x !== t))}>×</button>
          </span>
        ))}
        {typing ? (
          <span className="tag-new">
            <input ref={input} value={draft} placeholder="New tag" aria-label="New tag"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); finishNew(); }
                if (e.key === "Escape") { e.preventDefault(); setDraft(""); setTyping(false); }
              }} />
            <button type="button" className="small-button" onClick={finishNew}>Add</button>
            <button type="button" className="link" onClick={() => { setDraft(""); setTyping(false); }}>Cancel</button>
          </span>
        ) : (
          <select aria-label="Add a tag" value="" onChange={(e) => {
            const v = e.target.value;
            if (v === NEW) { setTyping(true); setTimeout(() => input.current?.focus()); }
            else add(v);
          }}>
            <option value="">Add a tag…</option>
            {available.filter((t) => !has(t)).map((t) => <option key={t} value={t}>{t}</option>)}
            <option value={NEW}>New tag…</option>
          </select>
        )}
      </div>
    </div>
  );
}
