import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FeedLink } from "@/components/feed/FeedBlock";
import type { FeedItem } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    getFeed: vi.fn(),
    recordFeedClick: vi.fn(),
    voteFeedItem: vi.fn(() => Promise.resolve({ vote: null })),
    saveFeedItem: vi.fn(),
    wikiIngestStatus: vi.fn(),
  };
});

const api = await import("@/lib/api");
const recordFeedClick = vi.mocked(api.recordFeedClick);
const voteFeedItem = vi.mocked(api.voteFeedItem);
const saveFeedItem = vi.mocked(api.saveFeedItem);
const wikiIngestStatus = vi.mocked(api.wikiIngestStatus);
const getFeed = vi.mocked(api.getFeed);

function feedItem(overrides: Partial<FeedItem> = {}): FeedItem {
  return {
    id: 7,
    url: "https://example.com/a",
    source_label: "Simon Willison",
    type: "ai",
    title: "Agents ship",
    snippet: "body",
    summary: "hot take",
    score: 1.2,
    published_at: null,
    vote: null,
    save_state: "none",
    wiki_path: null,
    save_error: null,
    why: {
      trust: 0.8,
      keywords: [{ keyword: "agents", weight: 2.0 }],
      recency: 0.5,
      score: 1.2,
    },
    ...overrides,
  };
}

function renderLink(item?: FeedItem) {
  const url = item?.url ?? "https://example.com/a";
  return render(
    <FeedLink id={item?.id ?? 7} url={url} title="Agents ship" take="hot take" item={item} />
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  voteFeedItem.mockImplementation((_id, v) => Promise.resolve({ vote: v === "none" ? null : v }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("Feed row controls", () => {
  it("clicking the link still records a click", () => {
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("link"));
    expect(recordFeedClick).toHaveBeenCalledWith(7);
  });

  it("tapping a control neither opens the link nor records a click", () => {
    renderLink(feedItem());
    const up = screen.getByRole("button", { name: "Upvote" });
    fireEvent.click(up);
    expect(voteFeedItem).toHaveBeenCalledWith(7, "up");
    expect(up.closest("a")).toBeNull();
    expect(recordFeedClick).not.toHaveBeenCalled();
    for (const button of screen.getAllByRole("button")) {
      expect(button.closest("a")).toBeNull();
    }
  });

  it("re-tapping a lit vote clears it", () => {
    renderLink(feedItem({ vote: "up" }));
    const up = screen.getByRole("button", { name: "Upvote" });
    expect(up.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(up);
    expect(voteFeedItem).toHaveBeenCalledWith(7, "none");
    expect(up.getAttribute("aria-pressed")).toBe("false");
  });

  it("a failed vote reverts the toggle", async () => {
    voteFeedItem.mockImplementationOnce(() => Promise.reject(new Error("500")));
    renderLink(feedItem({ vote: "up" }));
    const down = screen.getByRole("button", { name: "Downvote" });
    fireEvent.click(down);
    expect(down.getAttribute("aria-pressed")).toBe("true");
    await waitFor(() => expect(down.getAttribute("aria-pressed")).toBe("false"));
    expect(screen.getByRole("button", { name: "Upvote" }).getAttribute("aria-pressed")).toBe(
      "true"
    );
  });

  it("renders no controls without an item prop (a RestGroup row)", () => {
    renderLink(undefined);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("renders no controls for an item without an id", () => {
    renderLink(feedItem({ id: undefined as unknown as number }));
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("renders no save control for an unsafe url", () => {
    renderLink(feedItem({ url: "javascript:alert(1)" }));
    expect(screen.queryByRole("button", { name: "Save to vault" })).toBeNull();
    expect(screen.getByRole("button", { name: "Upvote" })).toBeTruthy();
  });

  it("the why disclosure shows the breakdown", () => {
    renderLink(feedItem());
    expect(screen.queryByText(/agents/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Why ranked" }));
    const panel = screen.getByText(/agents/).closest("dl");
    expect(panel?.textContent).toContain("0.8");
    expect(panel?.textContent).toContain("agents +2.0");
    expect(panel?.textContent).toContain("0.5");
  });

  it("renders no why control when why is null", () => {
    renderLink(feedItem({ why: null }));
    expect(screen.queryByRole("button", { name: "Why ranked" })).toBeNull();
  });

  it("shows a saved item's path and no save button", () => {
    renderLink(feedItem({ save_state: "saved", wiki_path: "Wiki/x.md" }));
    expect(screen.getByText(/Wiki\/x\.md/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save to vault" })).toBeNull();
  });

  it("shows a failed save's error and a Retry", () => {
    renderLink(feedItem({ save_state: "failed", save_error: "blocked" }));
    expect(screen.getByText("blocked")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("a 409 already-saved reply shows the Saved state", async () => {
    saveFeedItem.mockRejectedValueOnce(
      new api.ApiError(409, JSON.stringify({ detail: "already saved to Wiki/x.md" }))
    );
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    expect(await screen.findByText(/Saved · Wiki\/x\.md/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save to vault" })).toBeNull();
  });

  it("a save shows Saving…, polls, then Saved with the vault-relative path", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockResolvedValueOnce({ job_id: "job1", status: "fetching", message: "" });
    wikiIngestStatus
      .mockResolvedValueOnce({
        job_id: "job1",
        status: "compiling",
        error: "",
        result_title: "",
        result_path: "",
      })
      .mockResolvedValueOnce({
        job_id: "job1",
        status: "complete",
        error: "",
        result_title: "X",
        result_path: "/Users/me/vault/Wiki/x.md",
      });
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    expect(screen.getByText("Saving…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(wikiIngestStatus).toHaveBeenCalledWith("job1");
    expect(screen.getByText("Saved · Wiki/x.md")).toBeTruthy();
  });

  it("a failed job shows its error with a Retry", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockResolvedValueOnce({ job_id: "job1", status: "fetching", message: "" });
    wikiIngestStatus.mockResolvedValueOnce({
      job_id: "job1",
      status: "failed",
      error: "Content blocked by safety audit: x",
      result_title: "",
      result_path: "",
    });
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText("Content blocked by safety audit: x")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("overlapping votes: an older tap failing mid-flight does not undo the newer one", async () => {
    let rejectFirst: (e: Error) => void = () => {};
    let resolveSecond: (v: { vote: "down" }) => void = () => {};
    voteFeedItem
      .mockImplementationOnce(() => new Promise((_res, rej) => (rejectFirst = rej)))
      .mockImplementationOnce(() => new Promise((res) => (resolveSecond = res)));
    renderLink(feedItem());
    const up = screen.getByRole("button", { name: "Upvote" });
    const down = screen.getByRole("button", { name: "Downvote" });
    fireEvent.click(up);
    fireEvent.click(down);
    await act(async () => rejectFirst(new Error("500")));
    expect(down.getAttribute("aria-pressed")).toBe("true");
    await act(async () => resolveSecond({ vote: "down" }));
    expect(down.getAttribute("aria-pressed")).toBe("true");
    expect(up.getAttribute("aria-pressed")).toBe("false");
  });

  it("a failed latest vote reverts to the last confirmed vote", async () => {
    voteFeedItem
      .mockImplementationOnce(() => Promise.resolve({ vote: "up" }))
      .mockImplementationOnce(() => Promise.reject(new Error("500")));
    renderLink(feedItem());
    const up = screen.getByRole("button", { name: "Upvote" });
    const down = screen.getByRole("button", { name: "Downvote" });
    fireEvent.click(up);
    await waitFor(() => expect(voteFeedItem).toHaveBeenCalledTimes(1));
    await act(async () => {});
    fireEvent.click(down);
    await waitFor(() => expect(up.getAttribute("aria-pressed")).toBe("true"));
    expect(down.getAttribute("aria-pressed")).toBe("false");
  });

  it("a late reply to an older vote doesn't become the confirmed vote", async () => {
    let resolveFirst: (v: { vote: "up" }) => void = () => {};
    voteFeedItem
      .mockImplementationOnce(() => new Promise((res) => (resolveFirst = res)))
      .mockImplementationOnce(() => Promise.resolve({ vote: "down" }))
      .mockImplementationOnce(() => Promise.reject(new Error("500")));
    renderLink(feedItem());
    const up = screen.getByRole("button", { name: "Upvote" });
    const down = screen.getByRole("button", { name: "Downvote" });
    fireEvent.click(up); // request 1, answered late
    fireEvent.click(down); // request 2 confirms "down"
    await waitFor(() => expect(down.getAttribute("aria-pressed")).toBe("true"));
    await act(async () => resolveFirst({ vote: "up" }));
    fireEvent.click(up); // request 3 fails: revert to "down", not the stale "up"
    await waitFor(() => expect(voteFeedItem).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(down.getAttribute("aria-pressed")).toBe("true"));
    expect(up.getAttribute("aria-pressed")).toBe("false");
  });

  function feedWith(row: Partial<FeedItem>) {
    return { generated: true, sections: [], items: [feedItem(row)] };
  }

  it("a 409 in-progress reply follows the save through the feed until Saved", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockRejectedValueOnce(
      new api.ApiError(409, JSON.stringify({ detail: "save already in progress" }))
    );
    getFeed
      .mockResolvedValueOnce(feedWith({ save_state: "pending" }))
      .mockResolvedValueOnce(feedWith({ save_state: "saved", wiki_path: "Wiki/y.md" }));
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText("Saving…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(getFeed).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Saved · Wiki/y.md")).toBeTruthy();
  });

  it("a row loaded mid-save polls the feed and shows the failure", async () => {
    vi.useFakeTimers();
    getFeed.mockResolvedValueOnce(feedWith({ save_state: "failed", save_error: "fetch failed" }));
    renderLink(feedItem({ save_state: "pending" }));
    expect(screen.getByText("Saving…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText("fetch failed")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("a job that can't be polled hands over to the feed", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockResolvedValueOnce({ job_id: "job1", status: "fetching", message: "" });
    wikiIngestStatus.mockRejectedValueOnce(new api.ApiError(404, "{}"));
    getFeed.mockResolvedValueOnce(feedWith({ save_state: "saved", wiki_path: "Wiki/z.md" }));
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText("Saved · Wiki/z.md")).toBeTruthy();
    expect(screen.queryByText(/ApiError/)).toBeNull();
  });

  it("repeated feed-poll failures give up with a readable message", async () => {
    vi.useFakeTimers();
    getFeed.mockRejectedValue(new Error("network down"));
    renderLink(feedItem({ save_state: "pending" }));
    for (let i = 0; i < 3; i++) await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText("lost track of the save — refresh to check")).toBeTruthy();
    getFeed.mockReset();
  });

  it("polling stops after 15 minutes", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockResolvedValueOnce({ job_id: "job1", status: "fetching", message: "" });
    wikiIngestStatus.mockResolvedValue({
      job_id: "job1",
      status: "compiling",
      error: "",
      result_title: "",
      result_path: "",
    });
    renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    await act(() => vi.advanceTimersByTimeAsync(15 * 60_000 + 2_000));
    expect(screen.getByText("save timed out — refresh to check")).toBeTruthy();
    expect(wikiIngestStatus).toHaveBeenCalledTimes(450);
    wikiIngestStatus.mockReset();
  });

  it("unmounting stops the poll", async () => {
    vi.useFakeTimers();
    saveFeedItem.mockResolvedValueOnce({ job_id: "job1", status: "fetching", message: "" });
    const view = renderLink(feedItem());
    fireEvent.click(screen.getByRole("button", { name: "Save to vault" }));
    await act(() => vi.advanceTimersByTimeAsync(0));
    view.unmount();
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(wikiIngestStatus).not.toHaveBeenCalled();
  });
});
