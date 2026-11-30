import type { RadarChangeItem, RadarChanges, RadarTool } from "@/lib/radar";

function Group({ title, children }: { title: string; children: React.ReactNode }): React.JSX.Element {
  return (
    <div>
      <p className="text-[11px] font-semibold uppercase tracking-wide text-text-muted mb-1">{title}</p>
      <ul className="space-y-0.5">{children}</ul>
    </div>
  );
}

function toolItems(tools: RadarTool[]): React.ReactNode {
  return tools.map((t) => (
    <li key={t.slug} className="text-sm text-text">
      {t.name}
    </li>
  ));
}

function changeItems(items: RadarChangeItem[]): React.ReactNode {
  return items.map((c, i) => (
    <li key={`${c.tool.slug}-${i}`} className="text-sm text-text">
      {`${c.tool.name} → ${c.to_level ?? "unknown"}`}
    </li>
  ));
}

/** "Last 7 days": Radar's change events, grouped. Hidden when nothing changed. */
export function RadarWeek({
  week,
  weekDetail,
}: {
  week: RadarChanges | null;
  weekDetail: string | null;
}): React.JSX.Element | null {
  if (!week) {
    return weekDetail ? (
      <p className="text-[12px] text-text-muted">Last 7 days couldn&apos;t be loaded ({weekDetail}).</p>
    ) : null;
  }
  const { new: added, jumps, buzz, revived, faded } = week;
  if (!added.length && !jumps.length && !buzz.length && !revived.length && !faded.length) return null;
  return (
    <section className="glass-card p-5 space-y-3">
      <h2 className="text-sm font-semibold text-text">Last 7 days</h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {added.length > 0 && <Group title="New">{toolItems(added)}</Group>}
        {jumps.length > 0 && <Group title="Jumps">{changeItems(jumps)}</Group>}
        {buzz.length > 0 && <Group title="Buzz">{changeItems(buzz)}</Group>}
        {revived.length > 0 && <Group title="Revived">{changeItems(revived)}</Group>}
        {faded.length > 0 && <Group title="Faded">{changeItems(faded)}</Group>}
      </div>
    </section>
  );
}
