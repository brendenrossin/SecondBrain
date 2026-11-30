"use client";

import { Radar } from "lucide-react";
import { RadarTools } from "@/components/radar/RadarTools";

/** FEED-6 (spec 010): a read-only window over Radar's record of the dev tools engineers adopt. */
export default function RadarPage(): React.JSX.Element {
  return (
    <div className="h-full flex flex-col">
      <div className="flex items-center gap-2.5 px-6 h-14 border-b border-border shrink-0">
        <Radar className="w-4.5 h-4.5 text-text-dim" />
        <h1 className="text-base font-bold text-text tracking-tight">Radar</h1>
      </div>
      <div className="flex-1 overflow-y-auto px-4 md:px-6 py-6">
        <RadarTools />
      </div>
    </div>
  );
}
