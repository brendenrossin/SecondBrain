"use client";

import { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  asText,
  formatDate,
  formatStars,
  getRadarTool,
  safeHref,
  toolSubtitle,
  type RadarLevel,
  type RadarToolDetail,
} from "@/lib/radar";

const SIGHTINGS_SHOWN = 10;

export const LEVEL_COLORS: Record<RadarLevel, string> = {
  hot: "text-danger border-danger/30 bg-danger/10",
  rising: "text-warning border-warning/30 bg-warning/10",
  established: "text-success border-success/30 bg-success/10",
  faded: "text-text-dim border-text-dim/30 bg-text-dim/10",
  unknown: "text-text-muted border-text-muted/20 bg-text-muted/5",
};

export function Chip({ children, className }: { children: React.ReactNode; className?: string }): React.JSX.Element {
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

/** "github.com/x/orca" from a tool URL, for the panel's Open link. */
function toolHome(url: string | null): string {
  const href = safeHref(url);
  if (!href) return "";
  const u = new URL(href);
  return `${u.hostname.replace(/^www\./, "")}${u.pathname.replace(/\/$/, "")}`;
}

function Section({ title, children }: { title: string; children: React.ReactNode }): React.JSX.Element {
  return (
    <section className="space-y-1.5">
      <h3 className="text-[10px] font-semibold uppercase tracking-wide text-text-dim">{title}</h3>
      {children}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }): React.JSX.Element {
  return (
    <div>
      <p className="text-[10px] uppercase tracking-wide text-text-dim">{label}</p>
      <p className="text-sm text-text tabular-nums">{value}</p>
    </div>
  );
}

/** The right-hand decision panel for one tool (spec 011). */
function ToolPanel({ slug }: { slug: string }): React.JSX.Element {
  const [tool, setTool] = useState<RadarToolDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setTool(null);
    setError(null);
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

  if (error) return <p className="text-[12px] text-danger">Couldn&apos;t load details: {error}</p>;
  if (!tool) return <p className="text-[12px] text-text-muted">Loading…</p>;

  // Radar builds sightings and untrusted.sightings from one query: pair by index first, then
  // keep Radar's order (seen_at DESC, id DESC) — never re-sort, or titles attach to the wrong row.
  // Events with neither level are bookkeeping, not a change worth showing (spec 011).
  const history = tool.maturity_history.filter((e) => e.from_level || e.to_level);
  const thirdParty = tool.untrusted.sightings ?? [];
  const sightings = tool.sightings.map((s, i) => ({ s, text: thirdParty[i] ?? {} })).slice(0, SIGHTINGS_SHOWN);
  const subtitle = toolSubtitle(tool);
  const level = tool.maturity && tool.maturity !== "unknown" ? tool.maturity : null;

  return (
    <div className="space-y-5 text-[12px] text-text-muted">
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold text-text">{tool.name}</h2>
          {level && <Chip className={LEVEL_COLORS[level]}>{level}</Chip>}
          {tool.kind && <Chip>{tool.kind}</Chip>}
        </div>
        {subtitle && <p className="text-text-dim">{subtitle}</p>}
        {safeHref(tool.url) && <ExternalLink url={tool.url}>{`Open ${toolHome(tool.url)} ↗`}</ExternalLink>}
      </header>

      <div className="grid grid-cols-3 gap-3 rounded-lg border border-border/60 p-3">
        <Stat label="Stars" value={formatStars(tool.stars, tool.stars_delta_7d) ?? "—"} />
        <Stat label="Sources" value={String(tool.independent_sources)} />
        <Stat label="Weeks seen" value={String(tool.distinct_weeks)} />
      </div>

      <Section title="What it is">
        {tool.note ? (
          <p className="text-text">{tool.note}</p>
        ) : (
          <p className="text-text-dim">No summary yet. Radar triage will add what it is and why it matters.</p>
        )}
        {tool.aliases.length > 0 && <p>Also known as: {tool.aliases.join(", ")}</p>}
      </Section>

      <Section title="Your call">
        <p className="text-text">
          {tool.my_call ? `${tool.my_call}${tool.my_call_at ? ` · ${formatDate(tool.my_call_at)}` : ""}` : "Not decided"}
        </p>
        <p className="text-text-dim">
          Set my call with <code>radar_mark</code> in a Claude session.
        </p>
        {tool.my_call_history.length > 0 && (
          <ul>
            {tool.my_call_history.map((e, i) => (
              <li key={i}>
                {`${formatDate(e.at)} · ${asText(e.status)}`}
                {e.note ? ` — ${asText(e.note)}` : ""}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {history.length > 0 && (
        <Section title="Maturity history">
          <ul>
            {history.map((e, i) => (
              <li key={i}>{`${formatDate(e.at)} · ${asText(e.from_level) || "unknown"} → ${asText(e.to_level) || "unknown"}`}</li>
            ))}
          </ul>
        </Section>
      )}

      {sightings.length > 0 && (
        <Section title="From sources">
          <ul className="space-y-2">
            {sightings.map(({ s, text }, i) => (
              <li key={i} data-testid="radar-sighting">
                <span>{`${formatDate(s.seen_at)} · ${s.source_id} · `}</span>
                <ExternalLink url={s.url}>{asText(text.title) || s.url}</ExternalLink>
                {text.snippet ? <p className="text-text-dim">{asText(text.snippet)}</p> : null}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

/** Panel chrome: a sticky right column on desktop, a full-screen sheet with Back on the phone. */
export function RadarPanelFrame({
  slug,
  onClose,
}: {
  slug: string | null;
  onClose: () => void;
}): React.JSX.Element {
  return (
    <aside
      aria-label="Tool details"
      className={cn(
        slug ? "fixed inset-0 z-[60] overflow-y-auto bg-bg p-4" : "hidden",
        "md:static md:z-auto md:block md:bg-transparent md:p-0 md:sticky md:top-0 md:self-start"
      )}
    >
      <div className="glass-card p-5 md:max-h-[calc(100vh-7rem)] md:overflow-y-auto">
        {slug && (
          <button
            type="button"
            onClick={onClose}
            className="md:hidden mb-3 flex items-center gap-1 text-[12px] text-text-muted"
          >
            <ArrowLeft className="w-3.5 h-3.5" /> Back
          </button>
        )}
        {slug ? (
          <ToolPanel slug={slug} />
        ) : (
          <p className="text-[12px] text-text-dim">Select a tool to see what it is, where it&apos;s been seen, and your call.</p>
        )}
      </div>
    </aside>
  );
}
