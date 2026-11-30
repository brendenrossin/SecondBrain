/**
 * Radar (FEED-6, spec 010): types and fetchers for SecondBrain's read-only Radar proxy.
 *
 * Kept apart from api.ts/types.ts on purpose. The browser only ever talks to SecondBrain's
 * /api/v1/radar routes; it never reaches Radar itself.
 */

const BASE = "/api/v1/radar";
const TIMEOUT_MS = 30_000;

export type RadarLevel = "hot" | "rising" | "established" | "faded" | "unknown";
export type RadarCall = "assess" | "trial" | "adopt" | "pass";
export type RadarKind = "tool" | "harness" | "addon" | "library" | "technique" | "talk" | "other";
export type RadarPageState = "ok" | "disabled" | "unavailable" | "incompatible";

export const RADAR_LEVELS: RadarLevel[] = ["hot", "rising", "established", "faded", "unknown"];
export const RADAR_CALLS: RadarCall[] = ["assess", "trial", "adopt", "pass"];
export const RADAR_KINDS: RadarKind[] = [
  "tool",
  "harness",
  "addon",
  "library",
  "technique",
  "talk",
  "other",
];

export interface RadarTool {
  slug: string;
  name: string;
  kind: RadarKind | null;
  repo: string | null;
  note: string;
  url: string | null;
  origin: string;
  notable: boolean;
  maturity: RadarLevel | null;
  maturity_since: string | null;
  my_call: RadarCall | null;
  my_call_at: string | null;
  stars: number | null;
  stars_delta_7d: number | null;
  independent_sources: number;
  distinct_weeks: number;
  first_seen_at: string | null;
  last_seen_at: string | null;
}

export interface RadarChangeItem {
  tool: RadarTool;
  from_level: RadarLevel | null;
  to_level: RadarLevel | null;
  at: string;
}

export interface RadarChanges {
  since: string;
  until: string;
  new: RadarTool[];
  jumps: RadarChangeItem[];
  buzz: RadarChangeItem[];
  faded: RadarChangeItem[];
  revived: RadarChangeItem[];
}

export interface RadarSighting {
  source_id: string;
  url: string;
  seen_at: string;
  trusted: boolean;
  signal: Record<string, number>;
}

export interface RadarToolDetail extends RadarTool {
  aliases: string[];
  facts: Record<string, unknown>;
  maturity_history: { at?: string | null; kind?: string | null; from_level?: string | null; to_level?: string | null }[];
  my_call_history: { at?: string | null; status?: string | null; note?: string | null; actor?: string | null }[];
  sightings: RadarSighting[];
  sightings_total: number;
  /** Third-party text only — render as text, never HTML. */
  untrusted: Record<string, Record<string, unknown>[]>;
}

export interface RadarPageResponse {
  state: RadarPageState;
  detail: string | null;
  health_ok: boolean | null;
  tools: RadarTool[];
  next_cursor: string | null;
  week: RadarChanges | null;
  week_detail: string | null;
}

export interface RadarToolResponse {
  state: RadarPageState;
  detail: string | null;
  tool: RadarToolDetail | null;
}

/** The briefing's Radar fields (spec 010), read without touching types.ts. */
export type BriefingRadarFields = { radar_line?: string | null; radar_changes?: number };

/** Radar's list order (spec 012): "signal" is hot, rising, established, then stars; the default. */
export type RadarSort = "signal" | "recent";

export interface RadarFilters {
  maturity?: RadarLevel;
  status?: RadarCall;
  kind?: RadarKind;
  q?: string;
  sort?: RadarSort;
}

export interface RadarCallResponse {
  state: RadarPageState;
  detail: string | null;
  tool: RadarTool | null;
}

/** A fetch outcome: `ok` with the body, or the HTTP status and the API's `detail` text. */
export type Fetched<T> = { ok: true; body: T } | { ok: false; status: number; detail: string };

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<Fetched<T>> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(url, { ...init, signal: controller.signal });
    if (res.ok) return { ok: true, body: (await res.json()) as T };
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // not JSON: keep the status text
    }
    return { ok: false, status: res.status, detail };
  } finally {
    clearTimeout(timeout);
  }
}

export function radarPageUrl(filters: RadarFilters, cursor?: string | null): string {
  const params = new URLSearchParams();
  for (const key of ["maturity", "status", "kind", "q", "sort"] as const) {
    const value = filters[key];
    if (value) params.set(key, value);
  }
  if (cursor) params.set("cursor", cursor);
  const query = params.toString();
  return query ? `${BASE}?${query}` : BASE;
}

export function getRadarPage(
  filters: RadarFilters,
  cursor?: string | null
): Promise<Fetched<RadarPageResponse>> {
  return fetchJSON(radarPageUrl(filters, cursor));
}

/** Set my call on a tool (spec 012). SecondBrain forwards it to Radar server-side. */
export function setRadarCall(slug: string, status: RadarCall, note = ""): Promise<Fetched<RadarCallResponse>> {
  return fetchJSON(`${BASE}/tools/${encodeURIComponent(slug)}/call`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, note }),
  });
}

export function getRadarTool(slug: string): Promise<Fetched<RadarToolResponse>> {
  return fetchJSON(`${BASE}/tools/${encodeURIComponent(slug)}`);
}

/** Only http(s) URLs become links; anything else (javascript:, data:, …) stays text. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  try {
    new URL(url); // third-party data: a malformed URL must not throw during render
    return url;
  } catch {
    return null;
  }
}

/** Third-party values as display text: strings as-is, anything else JSON-encoded. */
export function asText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

/** Where a tool lives, in one short line: its repo, else its link's domain (spec 011). */
export function toolSubtitle(tool: Pick<RadarTool, "repo" | "url">): string | null {
  if (tool.repo) return tool.repo;
  const href = safeHref(tool.url);
  if (!href) return null;
  try {
    return new URL(href).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

/** "★8.2k +120": compact stars plus the 7-day change when there is one (spec 011). */
export function formatStars(stars: number | null, delta: number | null): string | null {
  if (stars === null) return null;
  const change = delta ? ` ${delta > 0 ? "+" : ""}${delta}` : "";
  return `★${compactCount(stars)}${change}`;
}

/** 950 → "950", 8200 → "8.2k", 12_400 → "12k". */
function compactCount(n: number): string {
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  if (n >= 1000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  return `${n}`;
}

/** "Nov 20, 2026" for an ISO date or timestamp; the raw text if it doesn't parse. */
export function formatDate(iso: string | null | undefined): string {
  return formatUtcDate(iso, { month: "short", day: "numeric", year: "numeric" });
}

/** "Nov 21" for a row; Radar keeps 12 months, so the year is noise there (spec 011). */
export function formatShortDate(iso: string | null | undefined): string {
  return formatUtcDate(iso, { month: "short", day: "numeric" });
}

function formatUtcDate(iso: string | null | undefined, options: Intl.DateTimeFormatOptions): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
}
