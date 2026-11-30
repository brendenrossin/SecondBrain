import Link from "next/link";
import { Radar } from "lucide-react";

/** The morning-brief Radar line (spec 010): a link to /radar, or nothing. */
export function RadarLine({ line }: { line: string | null | undefined }): React.JSX.Element | null {
  if (!line) return null;
  return (
    <Link
      href="/radar"
      className="glass-card flex items-center gap-2 px-5 py-3 text-sm text-text hover:text-accent transition-colors"
    >
      <Radar className="w-4 h-4 text-purple shrink-0" />
      <span>{line}</span>
    </Link>
  );
}
