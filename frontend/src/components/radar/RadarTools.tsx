"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  RADAR_CALLS,
  RADAR_KINDS,
  RADAR_LEVELS,
  formatShortDate,
  formatStars,
  getRadarPage,
  toolSubtitle,
  type RadarCall,
  type RadarChanges,
  type RadarFilters,
  type RadarKind,
  type RadarLevel,
  type RadarPageState,
  type RadarTool,
} from "@/lib/radar";
import { Chip, LEVEL_COLORS, RadarPanelFrame } from "@/components/radar/RadarPanel";
import { RadarStateNotice } from "@/components/radar/RadarStateNotice";
import { RadarWeek } from "@/components/radar/RadarWeek";

/** Rows per page: Radar returns 50 at a time and the page shows them 10 by 10 (spec 011). */
const PAGE_SIZE = 10;

function MaturityMark({ level }: { level: RadarLevel | null }): React.JSX.Element {
  if (!level || level === "unknown") {
    return (
      <span
        role="img"
        aria-label="maturity unknown"
        title="maturity unknown"
        className="w-2 h-2 rounded-full border border-text-dim/60 shrink-0"
      />
    );
  }
  return <Chip className={LEVEL_COLORS[level]}>{level}</Chip>;
}

function ToolRow({
  tool,
  selected,
  onSelect,
}: {
  tool: RadarTool;
  selected: boolean;
  onSelect: (slug: string) => void;
}): React.JSX.Element {
  const subtitle = toolSubtitle(tool);
  const stars = formatStars(tool.stars, tool.stars_delta_7d);
  const delta = tool.stars_delta_7d ?? 0;
  return (
    <li className="border-b border-border/50 last:border-0">
      <button
        type="button"
        data-testid="radar-row"
        onClick={() => onSelect(tool.slug)}
        aria-pressed={selected}
        className={cn(
          "w-full flex items-center gap-3 px-3 py-2.5 text-left hover:bg-surface-hover/40",
          selected && "bg-accent/10 shadow-[inset_2px_0_0_var(--color-accent)]"
        )}
      >
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-sm font-medium text-text truncate">{tool.name}</span>
            <MaturityMark level={tool.maturity} />
            {tool.kind && <Chip>{tool.kind}</Chip>}
            {tool.my_call && <Chip className="text-accent border-accent/30">{tool.my_call}</Chip>}
          </div>
          {subtitle && (
            <p data-testid="radar-row-subtitle" className="text-[11px] text-text-dim truncate">
              {subtitle}
            </p>
          )}
        </div>
        <div className="shrink-0 text-right">
          {stars && (
            <p className={cn("text-[11px] tabular-nums", delta > 0 ? "text-success" : "text-text-muted")}>{stars}</p>
          )}
          {tool.last_seen_at && <p className="text-[10px] text-text-dim">{formatShortDate(tool.last_seen_at)}</p>}
        </div>
      </button>
    </li>
  );
}

function FilterSelect<T extends string>({
  label,
  anyLabel,
  values,
  value,
  onChange,
}: {
  label: string;
  anyLabel: string;
  values: T[];
  value: T | undefined;
  onChange: (v: T | undefined) => void;
}): React.JSX.Element {
  return (
    <select
      aria-label={label}
      value={value ?? ""}
      onChange={(e) => onChange((e.target.value || undefined) as T | undefined)}
      className={cn(
        "text-[12px] rounded-md border px-2 py-1.5 bg-surface",
        value ? "border-accent/50 text-accent" : "border-border text-text-muted"
      )}
    >
      <option value="">{anyLabel}</option>
      {values.map((v) => (
        <option key={v} value={v}>
          {v}
        </option>
      ))}
    </select>
  );
}

interface PageData {
  state: RadarPageState;
  detail: string | null;
  healthOk: boolean | null;
  week: RadarChanges | null;
  weekDetail: string | null;
}

/** The Radar page body: notice, new & moving, filters, paged rows, detail panel (specs 010, 011). */
export function RadarTools(): React.JSX.Element {
  const [filters, setFilters] = useState<RadarFilters>({});
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<PageData | null>(null);
  const [tools, setTools] = useState<RadarTool[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [pageIndex, setPageIndex] = useState(0);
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
    setCursor(null); // no next page with the old filters' cursor until the new first page arrives
    setPageIndex(0);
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

  const pageStart = pageIndex * PAGE_SIZE;
  const pageTools = tools.slice(pageStart, pageStart + PAGE_SIZE);
  const hasLoadedNext = pageStart + PAGE_SIZE < tools.length;
  const hasNext = hasLoadedNext || (!!cursor && !moreError);

  /**
   * Show the next page. Past the loaded rows, fetch Radar's next batches (up to 3, since a batch can
   * dedupe to nothing): they first fill this page if it's short, and the page only advances when
   * rows exist beyond it. The loop carries its own cursor and seen-set (state updates aren't visible
   * mid-loop), and writes state once at the end.
   */
  async function nextPage(): Promise<void> {
    if (hasLoadedNext) {
      setPageIndex((i) => i + 1);
      return;
    }
    if (!cursor || loadingMore) return;
    const gen = generation.current;
    function stop(detail: string): void {
      setMoreError(detail);
      setCursor(null);
    }

    setLoadingMore(true);
    // Radar's daily run can move a tool between batches (Radar spec 004), so dedupe by slug.
    const seen = new Set(tools.map((t) => t.slug));
    const added: RadarTool[] = [];
    let next: string | null = cursor;
    let failed = false;
    try {
      for (let attempt = 0; attempt < 3 && next; attempt++) {
        const res = await getRadarPage(filters, next);
        if (gen !== generation.current) return; // the filters changed while this page was loading
        if (!res.ok || res.body.state !== "ok") {
          stop(res.ok ? (res.body.detail ?? `Radar is ${res.body.state}`) : res.detail);
          failed = true;
          break;
        }
        const fresh = res.body.tools.filter((t) => !seen.has(t.slug));
        fresh.forEach((t) => seen.add(t.slug));
        added.push(...fresh);
        next = res.body.next_cursor;
        if (fresh.length > 0) break;
      }
    } catch (e: unknown) {
      if (gen === generation.current) stop(String(e));
      failed = true;
    } finally {
      if (gen === generation.current) setLoadingMore(false);
    }
    if (gen !== generation.current) return;
    if (added.length > 0) setTools((prev) => [...prev, ...added]);
    if (!failed) setCursor(next);
    if (tools.length + added.length > pageStart + PAGE_SIZE) setPageIndex((i) => i + 1);
  }

  function setFilter<K extends keyof RadarFilters>(key: K, value: RadarFilters[K]): void {
    setFilters((prev) => ({ ...prev, [key]: value }));
  }

  if (!page) return <p className="text-sm text-text-muted">Loading Radar…</p>;

  const toolbar = (
    <div className="flex flex-wrap items-center gap-2" role="search">
      <label className="flex flex-1 min-w-48 items-center gap-2 rounded-md border border-border bg-surface px-2 py-1.5">
        <Search className="w-3.5 h-3.5 text-text-dim shrink-0" />
        <input
          type="search"
          aria-label="Search Radar"
          placeholder="Search tools…"
          value={search}
          maxLength={100}
          onChange={(e) => setSearch(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") setFilter("q", search.trim() || undefined);
          }}
          className="flex-1 bg-transparent text-[12px] text-text outline-none placeholder:text-text-dim"
        />
      </label>
      <select
        aria-label="Sort"
        value={filters.sort ?? "signal"}
        onChange={(e) => setFilter("sort", e.target.value === "recent" ? "recent" : undefined)}
        className="text-[12px] rounded-md border border-border bg-surface px-2 py-1.5 text-text-muted"
      >
        <option value="signal">Hot first</option>
        <option value="recent">Recently added</option>
      </select>
      <FilterSelect<RadarLevel>
        label="Maturity"
        anyLabel="Any maturity"
        values={RADAR_LEVELS}
        value={filters.maturity}
        onChange={(v) => setFilter("maturity", v)}
      />
      <FilterSelect<RadarCall>
        label="My call"
        anyLabel="Any call"
        values={RADAR_CALLS}
        value={filters.status}
        onChange={(v) => setFilter("status", v)}
      />
      <FilterSelect<RadarKind>
        label="Kind"
        anyLabel="Any kind"
        values={RADAR_KINDS}
        value={filters.kind}
        onChange={(v) => setFilter("kind", v)}
      />
    </div>
  );

  return (
    <div className="space-y-4">
      {page.state !== "ok" && <RadarStateNotice state={page.state} detail={page.detail} />}
      {page.state === "ok" && page.healthOk === false && (
        <p className="text-[12px] text-warning">Radar&apos;s last run had a failed stage; data may be stale.</p>
      )}
      {page.state === "ok" && <RadarWeek week={page.week} weekDetail={page.weekDetail} onSelect={setSelected} />}
      {toolbar}

      {page.state === "ok" && (
        <div className="md:grid md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] md:gap-4 md:items-start">
          <div className="glass-card">
            {tools.length === 0 ? (
              <p className="text-sm text-text-muted p-4">No tools match.</p>
            ) : (
              <ul>
                {pageTools.map((t) => (
                  <ToolRow key={t.slug} tool={t} selected={selected === t.slug} onSelect={setSelected} />
                ))}
              </ul>
            )}
            {(pageIndex > 0 || hasNext) && (
              <nav aria-label="Pages" className="flex items-center justify-between border-t border-border/50 px-3 py-2">
                <button
                  type="button"
                  onClick={() => setPageIndex((i) => Math.max(0, i - 1))}
                  disabled={pageIndex === 0}
                  className="flex items-center gap-1 text-[12px] text-text-muted hover:text-text disabled:opacity-30"
                >
                  <ChevronLeft className="w-3.5 h-3.5" /> Prev
                </button>
                <span className="text-[11px] text-text-dim tabular-nums">
                  {`${pageStart + 1}–${pageStart + pageTools.length} of ${tools.length}${cursor ? "+" : ""}`}
                </span>
                <button
                  type="button"
                  onClick={() => void nextPage()}
                  disabled={!hasNext || loadingMore}
                  className="flex items-center gap-1 text-[12px] text-accent hover:underline disabled:opacity-30 disabled:no-underline"
                >
                  Next <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </nav>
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
          <RadarPanelFrame
            slug={selected}
            onClose={() => setSelected(null)}
            onCalled={(updated) => setTools((prev) => prev.map((t) => (t.slug === updated.slug ? updated : t)))}
          />
        </div>
      )}
    </div>
  );
}
