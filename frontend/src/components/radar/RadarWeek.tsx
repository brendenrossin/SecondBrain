"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import type { RadarChangeItem, RadarChanges } from "@/lib/radar";

/** Names shown before "+N more": one line on desktop (spec 011). */
const VISIBLE = 10;

type WeekItem = { key: string; slug: string; label: string; dot: string };

const DOTS = {
  new: "bg-accent",
  jump: "bg-success",
  buzz: "bg-danger",
  revived: "bg-purple",
  faded: "bg-text-dim",
};

function changeItems(items: RadarChangeItem[], dot: string, label: (c: RadarChangeItem) => string): WeekItem[] {
  return items.map((c, i) => ({ key: `${dot}-${c.tool.slug}-${i}`, slug: c.tool.slug, label: label(c), dot }));
}

/** "New & moving": Radar's change events for the last 7 days, one clean line of names (spec 011). */
export function RadarWeek({
  week,
  weekDetail,
  onSelect,
}: {
  week: RadarChanges | null;
  weekDetail: string | null;
  onSelect: (slug: string) => void;
}): React.JSX.Element | null {
  const [expanded, setExpanded] = useState(false);
  if (!week) {
    return weekDetail ? (
      <p className="text-[12px] text-text-muted">New &amp; moving couldn&apos;t be loaded ({weekDetail}).</p>
    ) : null;
  }
  const items: WeekItem[] = [
    ...week.new.map((t) => ({ key: `new-${t.slug}`, slug: t.slug, label: t.name, dot: DOTS.new })),
    ...changeItems(week.jumps, DOTS.jump, (c) => `${c.tool.name} → ${c.to_level ?? "unknown"}`),
    ...changeItems(week.buzz, DOTS.buzz, (c) => `${c.tool.name} · buzzing`),
    ...changeItems(week.revived, DOTS.revived, (c) => `${c.tool.name} · revived`),
    ...changeItems(week.faded, DOTS.faded, (c) => `${c.tool.name} · faded`),
  ];
  if (items.length === 0) return null;

  const counts = [
    [week.new.length, "new"],
    [week.jumps.length, "moved up"],
    [week.buzz.length, "buzzing"],
    [week.revived.length, "revived"],
    [week.faded.length, "faded"],
  ]
    .filter(([n]) => n)
    .map(([n, label]) => `${n} ${label}`)
    .join(" · ");
  const shown = expanded ? items : items.slice(0, VISIBLE);
  const hidden = items.length - shown.length;

  return (
    <section className="glass-card px-5 py-3.5 space-y-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h2 className="text-sm font-semibold text-text">New &amp; moving</h2>
        <span className="text-[11px] text-text-dim">
          {counts} · tools that became notable or changed maturity in the last 7 days
        </span>
      </div>
      <div className="flex items-center gap-3">
        <ul
          aria-label="Changes in the last 7 days"
          className={cn(
            "flex min-w-0 flex-1 items-center gap-x-4 gap-y-1.5",
            expanded
              ? "flex-wrap"
              : "flex-nowrap overflow-hidden [mask-image:linear-gradient(to_right,black_85%,transparent)]"
          )}
        >
          {shown.map((item) => (
            <li key={item.key} className="shrink-0">
              <button
                type="button"
                data-testid="radar-week-chip"
                onClick={() => onSelect(item.slug)}
                className="flex items-center gap-1.5 text-[12px] text-text-muted hover:text-text"
              >
                <span aria-hidden className={cn("w-1.5 h-1.5 rounded-full shrink-0", item.dot)} />
                {item.label}
              </button>
            </li>
          ))}
        </ul>
        {items.length > VISIBLE && (
          <button
            type="button"
            onClick={() => setExpanded((e) => !e)}
            className="shrink-0 self-start text-[12px] text-accent hover:underline"
          >
            {hidden > 0 ? `+${hidden} more` : "Show less"}
          </button>
        )}
      </div>
    </section>
  );
}
