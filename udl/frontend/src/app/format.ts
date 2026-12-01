/** Date formatting shared by every screen. Dates from the API are ISO strings. */

const day = new Intl.DateTimeFormat("en-US", { day: "numeric", month: "short", year: "numeric" });
const moment = new Intl.DateTimeFormat("en-US", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });

/** "2026-12-01" -> "Dec 1, 2026". A date-only string is read as a local calendar date. */
export function formatDay(value: string | null | undefined): string {
  if (!value) return "—";
  const [y, m, d] = value.slice(0, 10).split("-").map(Number);
  return day.format(new Date(y, m - 1, d));
}

/** ISO timestamp -> "Oct 2, 2026, 9:15 AM". */
export function formatMoment(value: string | null | undefined): string {
  return value ? moment.format(new Date(value)) : "—";
}

const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];

/** A revision's name from an ISO date, as the server names it (core.models.revision_name):
 * "2026-07-15" -> "15 JUL 2026" with the default format "%d %b %Y". Knows %d %m %y %Y %b %B. */
export function revisionName(value: string, format = "%d %b %Y"): string {
  const [y, m, d] = value.slice(0, 10).split("-").map(Number);
  const pad = (n: number) => String(n).padStart(2, "0");
  const parts: Record<string, string> = { d: pad(d), m: pad(m), y: pad(y % 100), Y: String(y), b: MONTHS[m - 1], B: MONTHS[m - 1], "%": "%" };
  return format.replace(/%([dmyYbB%])/g, (_, token: string) => parts[token]).toUpperCase();
}

export function formatNumber(value: number | null | undefined): string {
  return (value ?? 0).toLocaleString("en-US");
}
