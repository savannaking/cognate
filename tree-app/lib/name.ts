/** A name with its suffix (Jr, Sr) after it, unless the name already ends with it. The one
 *  place the app adds a suffix: kitName and displayName both use it. */
export function withSuffix(name: string, suffix?: string | null) {
  const s = (suffix ?? "").trim();
  if (!s || name.toLowerCase() === s.toLowerCase() || name.toLowerCase().endsWith(` ${s.toLowerCase()}`)) return name;
  return name ? `${name} ${s}` : s;
}
