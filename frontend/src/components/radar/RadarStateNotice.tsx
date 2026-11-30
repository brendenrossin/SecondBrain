import { AlertTriangle, PowerOff, Unplug } from "lucide-react";
import type { RadarPageState } from "@/lib/radar";

type NoticeState = Exclude<RadarPageState, "ok">;

const NOTICES: Record<NoticeState, { icon: typeof Unplug; text: (detail: string) => string }> = {
  disabled: {
    icon: PowerOff,
    text: () => "Radar is turned off in SecondBrain (SECONDBRAIN_RADAR_ENABLED).",
  },
  unavailable: {
    icon: Unplug,
    text: (d) => `Radar isn't responding (${d}). Is com.radar.api running?`,
  },
  incompatible: {
    icon: AlertTriangle,
    text: (d) => `Radar's API doesn't match what SecondBrain expects (v1): ${d}.`,
  },
};

/** Why the Radar page has no data: off, down, or speaking a different API. */
export function RadarStateNotice({
  state,
  detail,
}: {
  state: NoticeState;
  detail: string | null;
}): React.JSX.Element {
  const { icon: Icon, text } = NOTICES[state];
  return (
    <div role="status" className="glass-card p-6 flex items-start gap-3">
      <Icon className="w-5 h-5 text-warning shrink-0 mt-0.5" />
      <p className="text-sm text-text">{text(detail ?? "no detail")}</p>
    </div>
  );
}
