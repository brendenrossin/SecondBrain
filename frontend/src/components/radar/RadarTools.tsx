"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import {
  RADAR_CALLS,
  RADAR_KINDS,
  RADAR_LEVELS,
  asText,
  getRadarPage,
  getRadarTool,
  safeHref,
  type RadarCall,
  type RadarChanges,
  type RadarFilters,
  type RadarKind,
  type RadarLevel,
  type RadarPageState,
  type RadarTool,
  type RadarToolDetail,
} from "@/lib/radar";
import { RadarStateNotice } from "@/components/radar/RadarStateNotice";
import { RadarWeek } from "@/components/radar/RadarWeek";

const SIGHTINGS_SHOWN = 10;

const LEVEL_COLORS: Record<RadarLevel, string> = {
  hot: "text-danger border-danger/30 bg-danger/10",
  rising: "text-warning border-warning/30 bg-warning/10",
  established: "text-success border-success/30 bg-success/10",
  faded: "text-text-dim border-text-dim/30 bg-text-dim/10",
  unknown: "text-text-muted border-text-muted/20 bg-text-muted/5",
};

function Chip({ children, className }: { children: React.ReactNode; className?: string }): React.JSX.Element {
  return (
    <span className={cn("text-[10px] px-1.5 py-0.5 rounded border border-border text-text-muted", className)}>
      {children}
    </span>
  );
}

function ExternalLink({ url, children }: { url: string | null | undefined; children: React.ReactNode }): React.JSX.Element {
  const href = safeHref(url);
  if (!href) return <span>{children}</span>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-accent hover:underline">
      {children}
    </a>
  );
}

function ToolCard({ slug }: { slug: string }): React.JSX.Element {
  const [tool, setTool] = useState<RadarToolDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getRadarTool(slug)
      .then((res) => {
        if (!live) return;
        if (!res.ok) setError(res.detail);
        else if (res.body.state !== "ok" || !res.body.tool) setError(res.body.detail ?? res.body.state);
        else setTool(res.body.tool);
      })
      .catch((e: unknown) => {
        if (live) setError(String(e));
      });
    return () => {
      live = false;
    };
  }, [slug]);

  if (error) return <p className="text-[12px] text-danger px-3 pb-3">Couldn&apos;t load details: {error}</p>;
  if (!tool) return <p className="text-[12px] text-text-muted px-3 pb-3">Loading…</p>;

  // Radar builds sightings and untrusted.sightings from one query: pair by index first, then
  // keep Radar's order (seen_at DESC, id DESC) — never re-sort, or titles attach to the wrong row.
  const thirdParty = tool.untrusted.sightings ?? [];
  const sightings = tool.sightings.map((s, i) => ({ s, text: thirdParty[i] ?? {} })).slice(0, SIGHTINGS_SHOWN);

  return (
    <div className="px-3 pb-3 space-y-3 text-[12px] text-text-muted">
      {tool.note && <p className="text-text">{tool.note}</p>}
      {tool.aliases.length > 0 && <p>Also known as: {tool.aliases.join(", ")}</p>}
      {tool.maturity_history.length > 0 && (
        <div>
          <p className="font-semibold text-text-dim">Maturity history</p>
          <ul>
            {tool.maturity_history.map((e, i) => (
              <li key={i}>{`${asText(e.at)} · ${asText(e.from_level) || "—"} → ${asText(e.to_level) || "—"}`}</li>
            ))}
          </ul>
        </div>
      )}
      {tool.my_call_history.length > 0 && (
        <div>
          <p className="font-semibold text-text-dim">My call history</p>
          <ul>
            {tool.my_call_history.map((e, i) => (
              <li key={i}>
                {`${asText(e.at)} · ${asText(e.status)}`}
                {e.note ? ` — ${asText(e.note)}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
      {sightings.length > 0 && (
        <div>
          <p className="font-semibold text-text-dim">From sources</p>
          <ul className="space-y-1">
            {sightings.map(({ s, text }, i) => (
              <li key={i} data-testid="radar-sighting">
                <span>{`${s.seen_at} · ${s.source_id} · `}</span>
                <ExternalLink url={s.url}>{asText(text.title) || s.url}</ExternalLink>
                {text.snippet ? <p className="text-text-dim">{asText(text.snippet)}</p> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-text-dim">
        Set my call with <code>radar_mark</code> in a Claude session.
      </p>
    </div>
  );
}

function ToolRow({ tool }: { tool: RadarTool }): React.JSX.Element {
  const [open, setOpen] = useState(false);
  const level: RadarLevel = tool.maturity ?? "unknown";
  const delta = tool.stars_delta_7d;
  return (
    <li className="border-b border-border/50 last:border-0">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="w-full flex flex-wrap items-center gap-2 px-3 py-2 text-left hover:bg-surface-hover/40"
      >
        <span className="text-sm font-medium text-text mr-1">{tool.name}</span>
        <Chip>{tool.kind ?? "—"}</Chip>
        <Chip className={LEVEL_COLORS[level]}>{level}</Chip>
        <Chip>{tool.my_call ?? "—"}</Chip>
        {tool.stars !== null && (
          <span className="text-[11px] text-text-dim">
            ★{tool.stars}
            {delta ? ` (${delta > 0 ? "+" : ""}${delta} 7d)` : ""}
          </span>
        )}
        {tool.last_seen_at && <span className="text-[11px] text-text-dim ml-auto">seen {tool.last_seen_at}</span>}
      </button>
      {open && <ToolCard slug={tool.slug} />}
    </li>
  );
}

function ChipFilter<T extends string>({
  label,
  values,
  value,
  onChange,
}: {
  label: string;
  values: T[];
  value: T | undefined;
  onChange: (v: T | undefined) => void;
}): React.JSX.Element {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1">
      {values.map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={value === v}
          onClick={() => onChange(value === v ? undefined : v)}
          className={cn(
            "text-[11px] px-2 py-0.5 rounded-full border",
            value === v ? "border-accent text-accent bg-accent/10" : "border-border text-text-muted"
          )}
        >
          {v}
        </button>
      ))}
    </div>
  );
}

interface PageData {
  state: RadarPageState;
  detail: string | null;
  healthOk: boolean | null;
  week: RadarChanges | null;
  weekDetail: string | null;
}

/** The Radar page body: notice, last 7 days, filters, rows, Load more (spec 010, Design §7). */
export function RadarTools(): React.JSX.Element {
  const [filters, setFilters] = useState<RadarFilters>({});
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<PageData | null>(null);
  const [tools, setTools] = useState<RadarTool[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  // Bumped on every first-page load: a response from an older filter set is dropped, so rows,
  // cursor and notice always match the current filters (code review, spec 010).
  const generation = useRef(0);

  const loadFirst = useCallback(async (f: RadarFilters) => {
    const gen = ++generation.current;
    function showUnavailable(detail: string): void {
      setPage({ state: "unavailable", detail, healthOk: null, week: null, weekDetail: null });
      setTools([]);
      setCursor(null);
    }

    setMoreError(null);
    setLoadingMore(false);
    setCursor(null); // no Load more with the old filters' cursor until the new first page arrives
    try {
      const res = await getRadarPage(f);
      if (gen !== generation.current) return;
      if (!res.ok) {
        showUnavailable(res.detail);
        return;
      }
      const b = res.body;
      setPage({ state: b.state, detail: b.detail, healthOk: b.health_ok, week: b.week, weekDetail: b.week_detail });
      setTools(b.tools);
      setCursor(b.next_cursor);
    } catch (e: unknown) {
      if (gen === generation.current) showUnavailable(String(e));
    }
  }, []);

  useEffect(() => {
    void loadFirst(filters);
  }, [filters, loadFirst]);

  async function loadMore(): Promise<void> {
    if (!cursor || loadingMore) return;
    const gen = generation.current;
    function stopLoadingMore(detail: string): void {
      setMoreError(detail);
      setCursor(null);
    }

    setLoadingMore(true);
    try {
      const res = await getRadarPage(filters, cursor);
      if (gen !== generation.current) return; // the filters changed while this page was loading
      if (!res.ok) {
        stopLoadingMore(res.detail);
      } else if (res.body.state !== "ok") {
        stopLoadingMore(res.body.detail ?? `Radar is ${res.body.state}`);
      } else {
        setTools((prev) => [...prev, ...res.body.tools]);
        setCursor(res.body.next_cursor);
      }
    } catch (e: unknown) {
      if (gen === generation.current) stopLoadingMore(String(e));
    } finally {
      if (gen === generation.current) setLoadingMore(false);
    }
  }

  function setFilter<K extends keyof RadarFilters>(key: K, value: RadarFilters[K]): void {
    setFilters((prev) => ({ ...prev, [key]: value }));
  }

  if (!page) return <p className="text-sm text-text-muted">Loading Radar…</p>;

  return (
    <div className="space-y-4">
      {page.state !== "ok" ? (
        <RadarStateNotice state={page.state} detail={page.detail} />
      ) : (
        <>
          {page.healthOk === false && (
            <p className="text-[12px] text-warning">Radar&apos;s last run had a failed stage; data may be stale.</p>
          )}
          <RadarWeek week={page.week} weekDetail={page.weekDetail} />
        </>
      )}

      <div className="glass-card p-4 space-y-2">
        <ChipFilter<RadarLevel>
          label="Maturity"
          values={RADAR_LEVELS}
          value={filters.maturity}
          onChange={(v) => setFilter("maturity", v)}
        />
        <ChipFilter<RadarCall>
          label="My call"
          values={RADAR_CALLS}
          value={filters.status}
          onChange={(v) => setFilter("status", v)}
        />
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Kind"
            value={filters.kind ?? ""}
            onChange={(e) => setFilter("kind", (e.target.value || undefined) as RadarKind | undefined)}
            className="text-[12px] bg-transparent border border-border rounded px-2 py-1 text-text"
          >
            <option value="">any kind</option>
            {RADAR_KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
          <input
            type="search"
            aria-label="Search Radar"
            placeholder="Search…"
            value={search}
            maxLength={100}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") setFilter("q", search.trim() || undefined);
            }}
            className="flex-1 min-w-40 text-[12px] bg-transparent border border-border rounded px-2 py-1 text-text"
          />
        </div>
      </div>

      {page.state === "ok" && (
        <div className="glass-card">
          {tools.length === 0 ? (
            <p className="text-sm text-text-muted p-4">No tools match.</p>
          ) : (
            <ul>
              {tools.map((t) => (
                <ToolRow key={t.slug} tool={t} />
              ))}
            </ul>
          )}
          {cursor && (
            <button
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              className="w-full text-[12px] text-accent py-2 disabled:opacity-50"
            >
              Load more
            </button>
          )}
          {moreError && (
            <div className="flex items-center gap-2 p-3 text-[12px] text-warning">
              <span>{moreError}</span>
              <button type="button" onClick={() => window.location.reload()} className="underline">
                Reload
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
