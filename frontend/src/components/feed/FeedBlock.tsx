"use client";

import { useEffect, useRef, useState } from "react";
import { Rss, ExternalLink, ThumbsUp, ThumbsDown, BookmarkPlus, Info } from "lucide-react";
import { cn, timeAgo } from "@/lib/utils";
import {
  ApiError,
  getFeed,
  recordFeedClick,
  saveFeedItem,
  voteFeedItem,
  wikiIngestStatus,
} from "@/lib/api";
import type { FeedResponse, FeedItem, FeedSaveState, FeedVote, FeedWhy } from "@/lib/types";

/**
 * Feed content is attacker-influenced — anyone who can land an entry in a
 * subscribed feed controls the link, and React does not sanitize `href`.
 * The backend already drops non-http(s) schemes at ingestion; this is the
 * second layer, so a stale row can never render a `javascript:` link.
 */
function safeHref(url: string): string | undefined {
  try {
    // No base URL on purpose: feed links are always absolute, and omitting it
    // keeps this safe to call during SSR where `window` does not exist.
    const { protocol } = new URL(url);
    return protocol === "http:" || protocol === "https:" ? url : undefined;
  } catch {
    return undefined;
  }
}

/** Per-type accent so AI and Sports read apart at a glance. */
const HEADING_COLOR: Record<string, string> = {
  AI: "text-accent",
  SPORTS: "text-success",
};

export function headingColor(heading: string): string {
  return HEADING_COLOR[heading] ?? "text-purple";
}

/** "Simon Willison · 3h" — either half may be missing, and both may be. */
function sourceMeta(source?: string, publishedAt?: string | null): string {
  return [source, timeAgo(publishedAt)].filter(Boolean).join(" · ");
}

const SAVE_POLL_MS = 2_000;
/** 15 minutes of polling: the server's stale-claim window (_SAVE_STALE_AFTER). */
const SAVE_MAX_POLLS = (15 * 60_000) / SAVE_POLL_MS;
/** Consecutive feed-poll failures before the row gives up and says so. */
const SAVE_MAX_ERRORS = 3;
const ALREADY_SAVED = "already saved to ";

/** "/Users/x/vault/Wiki/a.md" -> "Wiki/a.md"; the file name when there is no Wiki/ segment. */
function wikiRelative(resultPath: string): string {
  const at = resultPath.lastIndexOf("/Wiki/");
  return at >= 0 ? resultPath.slice(at + 1) : resultPath.split("/").pop() || resultPath;
}

const num = (n: number): string => n.toFixed(2);

function WhyPanel({ why }: { why: FeedWhy }): React.JSX.Element {
  return (
    <dl className="mt-1 ml-6 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[10px] text-text-dim">
      <dt>trust</dt>
      <dd>{num(why.trust)}</dd>
      <dt>keywords</dt>
      <dd>
        {why.keywords.length === 0
          ? "none"
          : why.keywords.map((k) => (
              <span key={k.keyword} className="mr-2">
                {k.keyword} +{num(k.weight)}
              </span>
            ))}
      </dd>
      <dt>recency</dt>
      <dd>{num(why.recency)}</dd>
      <dt>score</dt>
      <dd>{num(why.score)}</dd>
    </dl>
  );
}

const controlClass =
  "p-1 rounded-md text-text-dim hover:text-text hover:bg-white/[0.06] transition-colors";

function VoteButtons({ item }: { item: FeedItem }): React.JSX.Element {
  const [vote, setVote] = useState<FeedVote | null>(item.vote ?? null);
  // Taps can overlap: only the latest request may settle the UI, and a failure
  // reverts to the last vote the server confirmed, not to a stale optimistic one.
  const latest = useRef(0);
  const confirmed = useRef<FeedVote | null>(item.vote ?? null);
  const confirmedBy = useRef(0); // the request whose response set `confirmed`

  const tap = (pressed: FeedVote) => {
    const next = vote === pressed ? "none" : pressed;
    const request = ++latest.current;
    setVote(next === "none" ? null : next);
    voteFeedItem(item.id, next)
      .then((res) => {
        if (request > confirmedBy.current) {
          confirmed.current = res.vote;
          confirmedBy.current = request;
        }
        if (request === latest.current) setVote(res.vote);
      })
      .catch(() => {
        if (request === latest.current) setVote(confirmed.current);
      });
  };

  return (
    <>
      <button
        type="button"
        aria-label="Upvote"
        aria-pressed={vote === "up"}
        onClick={() => tap("up")}
        className={cn(controlClass, vote === "up" && "text-success")}
      >
        <ThumbsUp className="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        aria-label="Downvote"
        aria-pressed={vote === "down"}
        onClick={() => tap("down")}
        className={cn(controlClass, vote === "down" && "text-danger")}
      >
        <ThumbsDown className="w-3.5 h-3.5" />
      </button>
    </>
  );
}

/** Where a pending save's progress comes from: its job, or (no job id) the feed itself. */
type SaveWatch = { kind: "job"; jobId: string } | { kind: "feed" };
type SaveProgress = { state: FeedSaveState; wikiPath?: string | null; error?: string | null };

async function checkSave(watch: SaveWatch, itemId: number): Promise<SaveProgress> {
  if (watch.kind === "job") {
    const job = await wikiIngestStatus(watch.jobId);
    if (job.status === "complete") return { state: "saved", wikiPath: wikiRelative(job.result_path ?? "") };
    if (job.status === "failed") return { state: "failed", error: job.error || "save failed" };
    return { state: "pending" };
  }
  const feed = await getFeed();
  const row = feed.items.find((i) => i.id === itemId);
  if (!row) return { state: "failed", error: "item left the feed — refresh to check" };
  return { state: row.save_state ?? "none", wikiPath: row.wiki_path, error: row.save_error };
}

function SaveControl({ item }: { item: FeedItem }): React.JSX.Element {
  const [state, setState] = useState<FeedSaveState>(item.save_state ?? "none");
  const [wikiPath, setWikiPath] = useState<string | null>(item.wiki_path ?? null);
  const [error, setError] = useState<string | null>(item.save_error ?? null);
  const mounted = useRef(true);
  const timer = useRef<number | undefined>(undefined);

  const saved = (path: string) => {
    setState("saved");
    setWikiPath(path);
    setError(null);
  };
  const failed = (message: string) => {
    setState("failed");
    setError(message);
  };

  /**
   * Poll until the save settles, at most SAVE_MAX_POLLS times (the server's
   * 15-minute stale window). A job that can't be polled (API restart, evicted
   * job) hands over to the feed, which holds the authoritative save state.
   */
  const watch = (target: SaveWatch, attempt = 0, errors = 0) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (!mounted.current) return;
      if (attempt >= SAVE_MAX_POLLS) {
        failed("save timed out — refresh to check");
        return;
      }
      checkSave(target, item.id)
        .then((p) => {
          if (!mounted.current) return;
          if (p.state === "saved") saved(p.wikiPath ?? "");
          else if (p.state === "failed") failed(p.error || "save failed");
          else if (p.state === "none") setState("none");
          else watch(target, attempt + 1, 0);
        })
        .catch(() => {
          if (!mounted.current) return;
          if (target.kind === "job") watch({ kind: "feed" }, attempt + 1, 0);
          else if (errors + 1 >= SAVE_MAX_ERRORS) failed("lost track of the save — refresh to check");
          else watch(target, attempt + 1, errors + 1);
        });
    }, SAVE_POLL_MS);
  };

  useEffect(() => {
    mounted.current = true;
    // Loaded mid-save (another tab, or before a reload): follow it through the feed.
    if (item.save_state === "pending") watch({ kind: "feed" });
    return () => {
      mounted.current = false;
      window.clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount-only
  }, []);

  const save = () => {
    setState("pending");
    setError(null);
    saveFeedItem(item.id)
      .then((res) => mounted.current && watch({ kind: "job", jobId: res.job_id }))
      .catch((e: unknown) => {
        if (!mounted.current) return;
        const detail = e instanceof ApiError ? e.detail : undefined;
        if (e instanceof ApiError && e.status === 409 && detail?.startsWith(ALREADY_SAVED)) {
          saved(detail.slice(ALREADY_SAVED.length));
        } else if (e instanceof ApiError && e.status === 409) {
          watch({ kind: "feed" }); // in progress elsewhere: follow it
        } else {
          failed(detail ?? (e instanceof Error ? e.message : "save failed"));
        }
      });
  };

  if (state === "saved") {
    return <span className="text-[10px] text-success whitespace-nowrap">Saved · {wikiPath}</span>;
  }
  if (state === "pending") {
    return <span className="text-[10px] text-text-dim whitespace-nowrap">Saving…</span>;
  }
  if (state === "failed") {
    return (
      <span className="flex items-center gap-1 text-[10px] text-danger min-w-0">
        <span className="truncate max-w-[10rem]" title={error ?? undefined}>
          {error || "save failed"}
        </span>
        <button type="button" onClick={save} className={cn(controlClass, "text-[10px]")}>
          Retry
        </button>
      </span>
    );
  }
  return (
    <button type="button" aria-label="Save to vault" onClick={save} className={controlClass}>
      <BookmarkPlus className="w-3.5 h-3.5" />
    </button>
  );
}

export function FeedLink({
  id,
  url,
  title,
  take,
  source,
  publishedAt,
  item,
  className,
}: {
  id?: number;
  url: string;
  title: string;
  take?: string | null;
  source?: string;
  publishedAt?: string | null;
  /** The stored item. When present with an id, the row gets vote/save/why controls. */
  item?: FeedItem;
  className?: string;
}): React.JSX.Element {
  const [whyOpen, setWhyOpen] = useState(false);
  const meta = sourceMeta(source, publishedAt);
  const href = safeHref(url);
  const controlled = item !== undefined && item.id !== undefined;

  // An unsafe or unparseable URL still shows its title — it just isn't clickable.
  const Wrapper = href ? "a" : "div";

  const link = (
    <Wrapper
      {...(href
        ? {
            href,
            target: "_blank",
            rel: "noopener noreferrer",
            onClick: () => id !== undefined && recordFeedClick(id),
          }
        : {})}
      className={cn(
        "group flex items-start gap-2.5 py-2 -mx-2 px-2 rounded-lg transition-colors",
        href ? "hover:bg-white/[0.04]" : "opacity-60",
        controlled ? "flex-1 min-w-0" : className
      )}
    >
      <ExternalLink className="w-3.5 h-3.5 text-text-dim shrink-0 mt-0.5 group-hover:text-accent transition-colors" />
      <div className="flex-1 min-w-0">
        <p className="text-[13px] text-text font-medium break-words leading-snug">{title}</p>
        {take && (
          <p className="text-[12px] text-text-muted mt-0.5 break-words line-clamp-2">{take}</p>
        )}
        {meta && <p className="text-[10px] text-text-dim mt-1">{meta}</p>}
      </div>
    </Wrapper>
  );

  if (!controlled) return link;

  // Controls are siblings of the anchor, never inside it: a tap on one must
  // neither open the link nor record a click.
  return (
    <div className={className}>
      <div className="flex items-start gap-1">
        {link}
        <div className="flex items-center gap-0.5 shrink-0 pt-1.5">
          <VoteButtons item={item} />
          {href && <SaveControl item={item} />}
          {item.why && (
            <button
              type="button"
              aria-label="Why ranked"
              aria-expanded={whyOpen}
              onClick={() => setWhyOpen((o) => !o)}
              className={cn(controlClass, whyOpen && "text-accent")}
            >
              <Info className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>
      {whyOpen && item.why && <WhyPanel why={item.why} />}
    </div>
  );
}

/**
 * The feed's Today-surface block: the day's summarized sections only.
 * Renders nothing when the feature is off or nothing has been summarized,
 * so the briefing stays clean.
 */
export function FeedBlock({
  data: provided,
}: {
  /** Pass already-fetched data to avoid a second request. When omitted (the
   *  briefing surface), the block fetches for itself. */
  data?: FeedResponse;
} = {}): React.JSX.Element | null {
  const [fetched, setFetched] = useState<FeedResponse | null>(null);

  useEffect(() => {
    if (provided) return;
    let cancelled = false;
    getFeed()
      .then((res) => {
        if (!cancelled) setFetched(res);
      })
      .catch(() => {
        if (!cancelled) setFetched(null);
      });
    return () => {
      cancelled = true;
    };
  }, [provided]);

  const data = provided ?? fetched;
  if (!data || data.sections.length === 0) return null;

  const byUrl = new Map<string, FeedItem>(data.items.map((i) => [i.url, i]));

  return (
    <div className="glass-card p-5" style={{ borderColor: "rgba(251, 191, 36, 0.15)" }}>
      <div className="flex items-center gap-2 mb-3">
        <Rss className="w-4.5 h-4.5 text-warning" />
        <h2 className="text-sm font-semibold text-text">Feed</h2>
        {!data.generated && (
          <span className="text-[10px] text-text-dim">headlines only</span>
        )}
      </div>
      <div className="space-y-4">
        {data.sections.map((section) => (
          <div key={section.heading}>
            <p
              className={cn(
                "text-[11px] font-semibold uppercase tracking-wide mb-1",
                headingColor(section.heading)
              )}
            >
              {section.heading}
            </p>
            {section.overview && (
              <p className="text-[12px] text-text-muted leading-relaxed mt-1 mb-1.5">
                {section.overview}
              </p>
            )}
            {section.items.map((item) => {
              const stored = byUrl.get(item.url);
              return (
                <FeedLink
                  key={item.url}
                  id={stored?.id}
                  url={item.url}
                  title={item.title}
                  // On a fallback run the take is empty by design; the snippet
                  // keeps the day readable instead of a column of bare headlines.
                  take={item.take || stored?.snippet || null}
                  source={stored?.source_label}
                  publishedAt={stored?.published_at}
                  item={stored}
                />
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
