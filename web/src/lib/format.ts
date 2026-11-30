const SOURCES: Record<string, string> = {
  "ml:network": "Network pattern",
  "ml:anomaly": "Unusual activity",
  "ml:names": "Name match",
  "scenario:rapid_movement": "Rapid movement alert",
  "scenario:unusual_volume": "Unusual volume alert",
  "scenario:structuring": "Structuring alert",
};

export function sourceLabel(source: string): string {
  if (SOURCES[source]) return SOURCES[source];
  const [, rest = source] = source.split(":");
  const s = rest.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function shortDate(iso: string): string {
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export function dateTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function money(n: number, currency = "USD"): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(n);
}

export function count(n: number): string {
  return new Intl.NumberFormat("en-US").format(n);
}

export function pct(n: number | null | undefined, digits = 1): string {
  return n == null ? "–" : `${n.toFixed(digits)}%`;
}

export function runLabel(runId: string): string {
  const m = runId.match(/run-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})/);
  return m ? `${m[3]}/${m[2]} ${m[4]}:${m[5]}` : runId;
}

export function humanize(s: string): string {
  const t = s.replace(/[_.]/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
}
