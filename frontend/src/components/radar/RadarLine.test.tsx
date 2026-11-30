import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RadarLine } from "@/components/radar/RadarLine";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, getBriefing: vi.fn() };
});
vi.mock("@/components/feed/FeedBlock", () => ({
  FeedBlock: () => <div data-testid="feed-block">feed</div>,
}));

const api = await import("@/lib/api");
const { MorningBriefing } = await import("@/components/briefing/MorningBriefing");

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("RadarLine", () => {
  it("is a link to /radar with the line's text", () => {
    render(<RadarLine line="Radar: 2 new" />);
    const link = screen.getByRole("link", { name: /Radar: 2 new/ });
    expect(link.getAttribute("href")).toBe("/radar");
  });

  it("renders nothing without a line", () => {
    const { container } = render(<RadarLine line={null} />);
    expect(container.innerHTML).toBe("");
  });
});

describe("MorningBriefing", () => {
  it("mounts the Radar line after the feed block", async () => {
    vi.mocked(api.getBriefing).mockResolvedValue({
      today: "2026-11-29",
      today_display: "Sunday, November 29, 2026",
      overdue_tasks: [],
      due_today_tasks: [],
      aging_followups: [],
      yesterday_context: null,
      today_context: null,
      today_events: [],
      total_open: 0,
      feed_counts: {},
      radar_line: "Radar: 2 new",
      radar_changes: 2,
    } as Awaited<ReturnType<typeof api.getBriefing>>);
    render(<MorningBriefing />);
    const link = await screen.findByRole("link", { name: /Radar: 2 new/ });
    expect(link.getAttribute("href")).toBe("/radar");
    const feed = screen.getByTestId("feed-block");
    expect(feed.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
