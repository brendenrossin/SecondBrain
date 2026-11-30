import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import RadarPage from "@/app/(dashboard)/radar/page";
import type { RadarChanges, RadarPageResponse, RadarTool, RadarToolDetail } from "@/lib/radar";

// --- fixtures ---------------------------------------------------------------------------------

function tool(over: Partial<RadarTool> = {}): RadarTool {
  return {
    slug: "orca",
    name: "Orca",
    kind: "harness",
    repo: null,
    note: "",
    url: null,
    origin: "seed",
    notable: true,
    maturity: "hot",
    maturity_since: null,
    my_call: "trial",
    my_call_at: null,
    stars: 120,
    stars_delta_7d: 15,
    independent_sources: 2,
    distinct_weeks: 3,
    first_seen_at: "2026-11-01",
    last_seen_at: "2026-11-28",
    ...over,
  };
}

function week(over: Partial<RadarChanges> = {}): RadarChanges {
  return {
    since: "2026-11-22T12:00:00Z",
    until: "2026-11-29T12:00:00Z",
    new: [],
    jumps: [],
    buzz: [],
    faded: [],
    revived: [],
    ...over,
  };
}

function page(over: Partial<RadarPageResponse> = {}): RadarPageResponse {
  return {
    state: "ok",
    detail: null,
    health_ok: true,
    tools: [tool()],
    next_cursor: null,
    week: week(),
    week_detail: null,
    ...over,
  };
}

function detail(over: Partial<RadarToolDetail> = {}): RadarToolDetail {
  return {
    ...tool(),
    aliases: [],
    facts: {},
    maturity_history: [],
    my_call_history: [],
    sightings: [],
    sightings_total: 0,
    untrusted: { sightings: [] },
    ...over,
  };
}

// --- fetch stub: routes by URL, records every call ---------------------------------------------

type Reply = { status?: number; body: unknown } | Error;
let routes: ((url: string) => Reply | Promise<Reply> | undefined)[] = [];
const calls: string[] = [];

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function onPage(fn: (url: string) => Reply | Promise<Reply> | undefined) {
  routes.push((url) => (url.startsWith("/api/v1/radar?") || url === "/api/v1/radar" ? fn(url) : undefined));
}

function onTool(slug: string, reply: Reply) {
  routes.push((url) => (url === `/api/v1/radar/tools/${encodeURIComponent(slug)}` ? reply : undefined));
}

beforeEach(() => {
  routes = [];
  calls.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      calls.push(input);
      for (const route of [...routes].reverse()) {
        const reply = await route(input);
        if (reply instanceof Error) throw reply;
        if (reply) return json(reply.status ?? 200, reply.body);
      }
      return json(404, { detail: "not routed" });
    })
  );
});

afterEach(() => {
  // The browser only ever talks to SecondBrain's Radar proxy, never to Radar itself.
  for (const url of calls) {
    expect(url.startsWith("/api/v1/radar")).toBe(true);
    expect(url).not.toContain("8730");
  }
  cleanup();
  vi.unstubAllGlobals();
});

const lastPageCall = () => [...calls].reverse().find((u) => u.startsWith("/api/v1/radar?") || u === "/api/v1/radar")!;

async function renderPage(body: RadarPageResponse = page()) {
  onPage(() => ({ body }));
  render(<RadarPage />);
  await waitFor(() => expect(screen.queryByText("Loading Radar…")).toBeNull());
}

// --- scenarios ----------------------------------------------------------------------------------

describe("Radar page", () => {
  it("lists tools with their chips", async () => {
    await renderPage();
    const row = screen.getByRole("button", { name: /Orca/ });
    for (const text of ["harness", "hot", "trial"]) expect(within(row).getByText(text)).toBeTruthy();
  });

  it("hides an empty week", async () => {
    await renderPage(page({ week: week() }));
    expect(screen.queryByRole("heading", { name: "New & moving" })).toBeNull();
  });

  it("shows a short notice for a failed week, and still the tools", async () => {
    await renderPage(page({ week: null, week_detail: "non-JSON body from /v1/changes" }));
    expect(screen.getByText(/New & moving couldn.t be loaded/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
  });

  it.each([
    ["maturity dropdown", () => fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "rising" } }), "maturity=rising"],
    ["my-call dropdown", () => fireEvent.change(screen.getByLabelText("My call"), { target: { value: "trial" } }), "status=trial"],
    ["kind dropdown", () => fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "harness" } }), "kind=harness"],
    [
      "search",
      () => {
        const box = screen.getByLabelText("Search Radar");
        fireEvent.change(box, { target: { value: "mcp" } });
        fireEvent.keyDown(box, { key: "Enter" });
      },
      "q=mcp",
    ],
  ])("refetches with the %s's parameter", async (_name, act, param) => {
    await renderPage();
    act();
    await waitFor(() => expect(lastPageCall()).toContain(param));
    expect(lastPageCall()).not.toContain("cursor");
  });

  it("combines filters", async () => {
    await renderPage();
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "rising" } });
    await waitFor(() => expect(lastPageCall()).toContain("maturity=rising"));
    fireEvent.change(screen.getByLabelText("My call"), { target: { value: "trial" } });
    await waitFor(() => expect(lastPageCall()).toContain("status=trial"));
    expect(lastPageCall()).toContain("maturity=rising");
  });

  it("keeps the filters when Next fetches Radar's next batch into a short page", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { body: page({ tools: [tool({ slug: "two", name: "Second" })], week: null, next_cursor: null }) }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    await screen.findByLabelText("Maturity");
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "hot" } });
    await waitFor(() => expect(lastPageCall()).toContain("maturity=hot"));
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    await screen.findByRole("button", { name: /Second/ });
    expect(lastPageCall()).toContain("maturity=hot");
    expect(lastPageCall()).toContain("cursor=c1");
    // Page 1 had room, so the fetched row fills it rather than opening an empty page 2.
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
    // Everything now fits on page 1 and Radar has no more, so the pager goes away.
    expect(screen.queryByRole("navigation", { name: "Pages" })).toBeNull();
  });

  it("pages ten rows at a time with Prev and Next", async () => {
    const many = Array.from({ length: 23 }, (_, i) => tool({ slug: `t${i}`, name: `Tool${i}` }));
    await renderPage(page({ tools: many }));
    expect(screen.getAllByTestId("radar-row")).toHaveLength(10);
    expect(screen.getByText("1–10 of 23")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Next/ }));
    fireEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(screen.getAllByTestId("radar-row")).toHaveLength(3);
    expect(screen.getByText("21–23 of 23")).toBeTruthy();
    expect((screen.getByRole("button", { name: /Next/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /Prev/ }));
    expect(screen.getByRole("button", { name: /Tool10/ })).toBeTruthy();
    expect(calls.filter((u) => u.includes("cursor="))).toHaveLength(0);
  });

  it("replaces the rows and returns to page 1 when a filter changes after paging", async () => {
    onPage((url) => {
      if (url.includes("maturity=established")) return { body: page({ tools: [tool({ slug: "z", name: "Zed" })] }) };
      if (url.includes("cursor=c1")) return { body: page({ tools: [tool({ slug: "two", name: "Second" })], next_cursor: null }) };
      return { body: page({ next_cursor: "c1" }) };
    });
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    await screen.findByRole("button", { name: /Second/ });
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "established" } });
    await screen.findByRole("button", { name: /Zed/ });
    expect(screen.queryByRole("button", { name: /Orca/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Second/ })).toBeNull();
  });

  it("shows no pager when everything fits on one page", async () => {
    await renderPage(page({ next_cursor: null }));
    expect(screen.queryByRole("navigation", { name: "Pages" })).toBeNull();
  });

  it("keeps the rows and offers a reload on a bad cursor", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { status: 422, body: { detail: "invalid cursor; reload the page" } }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    await screen.findByText("invalid cursor; reload the page");
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Next/ })).toBeNull();
  });

  it("expands a row into the detail card", async () => {
    onTool("orca", {
      body: {
        state: "ok",
        detail: null,
        tool: detail({
          note: "agent orchestrator",
          aliases: ["orca-ai"],
          maturity_history: [{ at: "2026-11-20", from_level: "unknown", to_level: "hot" }],
          my_call_history: [{ at: "2026-11-21", status: "trial", note: "try in witt" }],
          sightings: [{ source_id: "hn", url: "https://news.ycombinator.com/item?id=1", seen_at: "2026-11-25", trusted: true, signal: {} }],
          untrusted: { sightings: [{ url: "https://news.ycombinator.com/item?id=1", title: "Show HN: Orca", snippet: "an orchestrator" }] },
        }),
      },
    });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    for (const text of ["agent orchestrator", "Also known as: orca-ai", "Show HN: Orca", "an orchestrator"]) {
      expect(await screen.findByText(text)).toBeTruthy();
    }
    expect(screen.getByText(/unknown → hot/)).toBeTruthy();
    expect(screen.getByText(/try in witt/)).toBeTruthy();
    expect(screen.getByText(/· hn ·/)).toBeTruthy();
    expect(screen.getByText("radar_mark")).toBeTruthy();
  });

  it("keeps Radar's sighting order and each sighting's own title", async () => {
    const dates = ["2026-11-28", "2026-11-28", "2026-11-27", "2026-11-27", "2026-11-27", "2026-11-26",
      "2026-11-25", "2026-11-25", "2026-11-24", "2026-11-23", "2026-11-22", "2026-11-21"];
    const sightings = dates.map((d, i) => ({ source_id: `src${i}`, url: `https://x.test/${i}`, seen_at: d, trusted: true, signal: {} }));
    const untrusted = { sightings: dates.map((_d, i) => ({ url: `https://x.test/${i}`, title: `title-${i}`, snippet: "" })) };
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ sightings, untrusted }) } });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    await screen.findByText("title-0");
    const items = screen.getAllByTestId("radar-sighting");
    expect(items).toHaveLength(10);
    items.forEach((item, i) => {
      expect(item.textContent).toContain(`src${i}`);
      expect(item.textContent).toContain(`title-${i}`);
    });
  });

  it("shows why details failed", async () => {
    onTool("orca", { status: 404, body: { detail: "no radar tool 'orca'" } });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    expect(await screen.findByText(/Couldn.t load details/)).toBeTruthy();
    expect(screen.getByText(/no radar tool 'orca'/)).toBeTruthy();
  });

  it.each([
    ["disabled", null, "turned off"],
    ["unavailable", "ConnectError at 127.0.0.1:8730", "isn't responding"],
    ["incompatible", "HTTP 404 from /v1/health", "doesn't match"],
  ] as const)("shows a clear notice for %s", async (state, detailText, text) => {
    await renderPage(page({ state, detail: detailText, tools: [], week: null, health_ok: null }));
    const notice = screen.getByRole("status");
    expect(notice.textContent).toContain(text);
    if (detailText) expect(notice.textContent).toContain(detailText);
    expect(screen.queryByRole("button", { name: /Orca/ })).toBeNull();
  });

  it.each([
    ["a rejected fetch", new TypeError("Failed to fetch") as Reply],
    ["an HTTP 500", { status: 500, body: { detail: "boom" } } as Reply],
  ])("shows the unavailable notice when SecondBrain fails with %s", async (_name, reply) => {
    onPage(() => reply);
    render(<RadarPage />);
    const notice = await screen.findByRole("status");
    expect(notice.textContent).toContain("isn't responding");
  });

  it("warns when Radar's last run had a failed stage", async () => {
    await renderPage(page({ health_ok: false }));
    expect(screen.getByText(/last run had a failed stage/)).toBeTruthy();
  });
});

describe("Radar page UI polish (spec 011)", () => {
  const named = (n: number) => Array.from({ length: n }, (_, i) => tool({ slug: `t${i}`, name: `Tool${i}` }));

  it("shows the last 7 days as a compact chip strip with +N more", async () => {
    await renderPage(page({ week: week({ new: named(12) }) }));
    expect(screen.getAllByTestId("radar-week-chip")).toHaveLength(10);
    fireEvent.click(screen.getByRole("button", { name: "+2 more" }));
    expect(screen.getAllByTestId("radar-week-chip")).toHaveLength(12);
    expect(screen.getByRole("button", { name: "Show less" })).toBeTruthy();
  });

  it("shows every chip and no toggle for a small week", async () => {
    await renderPage(page({ week: week({ new: named(3) }) }));
    expect(screen.getAllByTestId("radar-week-chip")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /more/ })).toBeNull();
  });

  it("reads a jump as one chip", async () => {
    await renderPage(page({ week: week({ jumps: [{ tool: tool(), from_level: "hot", to_level: "established", at: "x" }] }) }));
    expect(screen.getByText("Orca → established").getAttribute("data-testid")).toBe("radar-week-chip");
  });

  it("shows only the signals that exist on a row", async () => {
    await renderPage(page({ tools: [tool({ maturity: null, my_call: null, kind: null })] }));
    const row = screen.getByRole("button", { name: /Orca/ });
    expect(row.textContent).not.toContain("—");
    expect(within(row).queryByText("unknown")).toBeNull();
    expect(within(row).getByRole("img", { name: "maturity unknown" })).toBeTruthy();
  });

  it("marks a literal unknown maturity quietly", async () => {
    await renderPage(page({ tools: [tool({ maturity: "unknown" })] }));
    const row = screen.getByRole("button", { name: /Orca/ });
    expect(within(row).queryByText("unknown")).toBeNull();
    expect(within(row).getByRole("img", { name: "maturity unknown" })).toBeTruthy();
  });

  it.each([
    ["x/orca", "https://github.com/x/orca", "x/orca"],
    [null, "https://www.latent.space/p/artcraft", "latent.space"],
    [null, null, null],
    [null, "javascript:alert(1)", null],
  ])("subtitles repo=%s url=%s as %s", async (repo, url, subtitle) => {
    await renderPage(page({ tools: [tool({ repo, url })] }));
    const sub = screen.queryByTestId("radar-row-subtitle");
    expect(sub?.textContent ?? null).toBe(subtitle);
  });

  it.each([
    [8215, 120, "★8.2k +120"],
    [467, 0, "★467"],
    [82157, null, "★82k"],
  ])("shows stars %s with delta %s as %s", async (stars, delta, text) => {
    await renderPage(page({ tools: [tool({ stars, stars_delta_7d: delta })] }));
    expect(within(screen.getByRole("button", { name: /Orca/ })).getByText(text)).toBeTruthy();
  });

  it("puts search and labelled dropdowns in one toolbar", async () => {
    await renderPage();
    const toolbar = screen.getByRole("search");
    for (const [label, any] of [["Maturity", "Any maturity"], ["My call", "Any call"], ["Kind", "Any kind"]]) {
      const select = within(toolbar).getByLabelText(label) as HTMLSelectElement;
      expect(select.tagName).toBe("SELECT");
      expect(select.selectedOptions[0].textContent).toBe(any);
    }
    expect(within(toolbar).getByLabelText("Search Radar")).toBeTruthy();
  });

  it("opens the decision panel for a selected row and closes it with Back", async () => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ note: "an orchestrator" }) } });
    await renderPage();
    const panel = screen.getByRole("complementary", { name: "Tool details" });
    expect(within(panel).getByText(/Select a tool/)).toBeTruthy();
    const row = screen.getByTestId("radar-row");
    fireEvent.click(row);
    expect(row.getAttribute("aria-pressed")).toBe("true");
    expect(await within(panel).findByRole("heading", { name: "Orca" })).toBeTruthy();
    expect(within(panel).getByText("an orchestrator")).toBeTruthy();
    for (const label of ["Stars", "Sources", "Weeks seen"]) expect(within(panel).getByText(label)).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: /Back/ }));
    expect(within(panel).getByText(/Select a tool/)).toBeTruthy();
  });

  it("says a summary is coming when Radar has no note", async () => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ note: "", my_call: null }) } });
    await renderPage();
    fireEvent.click(screen.getByTestId("radar-row"));
    expect(await screen.findByText(/No summary yet/)).toBeTruthy();
    expect(screen.getByText("Not decided")).toBeTruthy();
  });

  it("opens the panel from a New & moving chip", async () => {
    const herder = tool({ slug: "herder", name: "Herder" });
    onTool("herder", { body: { state: "ok", detail: null, tool: detail({ slug: "herder", name: "Herder" }) } });
    await renderPage(page({ week: week({ new: [herder] }) }));
    fireEvent.click(screen.getByTestId("radar-week-chip"));
    const panel = screen.getByRole("complementary", { name: "Tool details" });
    expect(await within(panel).findByRole("heading", { name: "Herder" })).toBeTruthy();
  });

  it("shows readable dates and skips empty history events", async () => {
    onTool("orca", {
      body: {
        state: "ok",
        detail: null,
        tool: detail({
          maturity_history: [
            { at: "2026-11-30T00:38:34Z", from_level: null, to_level: null },
            { at: "2026-11-20T10:00:00Z", from_level: "unknown", to_level: "hot" },
          ],
        }),
      },
    });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    expect(await screen.findByText("Nov 20, 2026 · unknown → hot")).toBeTruthy();
    expect(document.body.textContent).not.toContain("— → —");
    expect(document.body.textContent).not.toContain("2026-11-30T00:38:34");
  });

  it("shows a short last-seen date on rows", async () => {
    await renderPage(page({ tools: [tool({ last_seen_at: "2026-11-21", stars: null })] }));
    const row = screen.getByRole("button", { name: /Orca/ });
    expect(within(row).getByText("Nov 21")).toBeTruthy();
    expect(row.textContent).not.toContain("2026");
  });

  it.each([
    ["https://github.com/x/orca", "Open github.com/x/orca ↗"],
    [null, null],
    ["javascript:alert(1)", null],
  ])("links the card to the tool itself for url %s", async (url, text) => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ url, note: "card" }) } });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    await screen.findByText("card");
    const open = screen.queryByRole("link", { name: /^Open / });
    if (!text) {
      expect(open).toBeNull();
      return;
    }
    expect(open?.textContent).toBe(text);
    expect(open?.getAttribute("href")).toBe(url);
    expect(open?.getAttribute("rel")).toBe("noopener noreferrer nofollow");
  });

  it("hides the history section when every event is empty", async () => {
    onTool("orca", {
      body: { state: "ok", detail: null, tool: detail({ note: "n", maturity_history: [{ at: "2026-11-30T00:38:34Z", from_level: null, to_level: null }] }) },
    });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    await screen.findByText("n");
    expect(screen.queryByText("Maturity history")).toBeNull();
  });
});

describe("Radar page request races (code review)", () => {
  function deferred() {
    let resolve!: (r: Reply) => void;
    const promise = new Promise<Reply>((r) => (resolve = r));
    return { promise, resolve };
  }

  it("drops a slower response for filters that are no longer selected", async () => {
    const slowHot = deferred();
    onPage((url) => {
      if (url.includes("maturity=hot")) return slowHot.promise;
      if (url.includes("maturity=rising")) return { body: page({ tools: [tool({ slug: "r", name: "Riser" })] }) };
      return { body: page() };
    });
    render(<RadarPage />);
    await screen.findByLabelText("Maturity");
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "hot" } });
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "rising" } });
    await screen.findByRole("button", { name: /Riser/ });
    slowHot.resolve({ body: page({ tools: [tool({ slug: "h", name: "Stale" })] }) });
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("button", { name: /Stale/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Riser/ })).toBeTruthy();
  });

  it("fetches the next page once while a page is in flight", async () => {
    const slowMore = deferred();
    onPage((url) => (url.includes("cursor=c1") ? slowMore.promise : { body: page({ next_cursor: "c1" }) }));
    render(<RadarPage />);
    const more = await screen.findByRole("button", { name: /Next/ });
    fireEvent.click(more);
    fireEvent.click(more);
    slowMore.resolve({ body: page({ tools: [tool({ slug: "two", name: "Second" })], week: null, next_cursor: null }) });
    await screen.findByRole("button", { name: /Second/ });
    expect(calls.filter((u) => u.includes("cursor=c1"))).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Second/ })).toHaveLength(1);
  });

  it("hides the pager while a new first page loads", async () => {
    const slowHot = deferred();
    onPage((url) => (url.includes("maturity=hot") ? slowHot.promise : { body: page({ next_cursor: "c1" }) }));
    render(<RadarPage />);
    await screen.findByRole("button", { name: /Next/ });
    fireEvent.change(screen.getByLabelText("Maturity"), { target: { value: "hot" } });
    await waitFor(() => expect(screen.queryByRole("button", { name: /Next/ })).toBeNull());
    slowHot.resolve({ body: page({ tools: [tool({ slug: "h", name: "Hotter" })], next_cursor: "c2" }) });
    await screen.findByRole("button", { name: /Hotter/ });
    expect(screen.getByRole("button", { name: /Next/ })).toBeTruthy();
    expect(calls.some((u) => u.includes("cursor=c1"))).toBe(false);
  });

  it("explains a Radar failure on a follow-up page", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { body: page({ state: "unavailable", detail: "ConnectError at 127.0.0.1:8730", tools: [], week: null }) }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    expect(await screen.findByText("ConnectError at 127.0.0.1:8730")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
  });
});

describe("third-party text safety", () => {
  const payload = "<img src=x onerror=alert(1)>";

  it("renders third-party strings as text, never HTML", async () => {
    onTool("orca", {
      body: {
        state: "ok",
        detail: null,
        tool: detail({
          name: payload,
          note: payload,
          aliases: [payload],
          sightings: [{ source_id: "hn", url: "https://x.test/1", seen_at: "2026-11-25", trusted: true, signal: {} }],
          untrusted: { sightings: [{ url: "https://x.test/1", title: payload, snippet: payload }] },
        }),
      },
    });
    await renderPage(page({ tools: [tool({ name: payload })] }));
    fireEvent.click(screen.getAllByTestId("radar-row").find((b) => b.textContent?.includes(payload))!);
    await screen.findByText(`Also known as: ${payload}`);
    expect(screen.getAllByText(payload).length).toBeGreaterThanOrEqual(3);
    expect(document.querySelector("img")).toBeNull();
  });

  it("has no raw HTML injection in the Radar components", () => {
    const dirs = [join(__dirname), join(__dirname, "../../app/(dashboard)/radar")];
    for (const dir of dirs) {
      for (const file of readdirSync(dir).filter((f) => /\.tsx?$/.test(f) && !f.includes(".test."))) {
        expect(readFileSync(join(dir, file), "utf8")).not.toContain("dangerouslySetInner" + "HTML");
      }
    }
  });

  it.each([
    ["javascript:alert(1)", false],
    ["https://github.com/x/y", true],
  ])("links %s only when it is http(s)", async (url, linked) => {
    onTool("orca", {
      body: {
        state: "ok",
        detail: null,
        tool: detail({
          sightings: [{ source_id: "hn", url, seen_at: "2026-11-25", trusted: true, signal: {} }],
          untrusted: { sightings: [{ url, title: "a sighting", snippet: "" }] },
        }),
      },
    });
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: /Orca/ }));
    const title = await screen.findByText("a sighting");
    // React 19 rewrites javascript: hrefs itself, so check that no link is rendered at all.
    const anchor = title.closest("a");
    if (!linked) {
      expect(anchor).toBeNull();
      return;
    }
    expect(anchor?.getAttribute("href")).toBe(url);
    expect(anchor?.getAttribute("rel")).toBe("noopener noreferrer nofollow");
    expect(anchor?.getAttribute("target")).toBe("_blank");
  });
});

describe("Radar calls and sort (spec 012)", () => {
  function onCall(slug: string, reply: Reply) {
    routes.push((url) => (url === `/api/v1/radar/tools/${slug}/call` ? reply : undefined));
  }

  it("sets my call from the panel and updates the row", async () => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ my_call: null }) } });
    onCall("orca", { body: { state: "ok", detail: null, tool: tool({ my_call: "trial" }) } });
    await renderPage(page({ tools: [tool({ my_call: null })] }));
    fireEvent.click(screen.getByTestId("radar-row"));
    const group = await screen.findByRole("group", { name: "Your call" });
    fireEvent.click(within(group).getByRole("button", { name: "Trial" }));
    await waitFor(() => expect(within(group).getByRole("button", { name: "Trial" }).getAttribute("aria-pressed")).toBe("true"));
    const fetchMock = vi.mocked(fetch);
    const post = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/tools/orca/call"))!;
    expect((post[1] as RequestInit).method).toBe("POST");
    expect(JSON.parse(String((post[1] as RequestInit).body))).toEqual({ status: "trial", note: "" });
    expect(within(screen.getByTestId("radar-row")).getByText("trial")).toBeTruthy();
  });

  it("shows why a call failed and keeps the old call", async () => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ my_call: null }) } });
    onCall("orca", { body: { state: "unavailable", detail: "ConnectError at 127.0.0.1:8730", tool: null } });
    await renderPage(page({ tools: [tool({ my_call: null })] }));
    fireEvent.click(screen.getByTestId("radar-row"));
    const group = await screen.findByRole("group", { name: "Your call" });
    fireEvent.click(within(group).getByRole("button", { name: "Adopt" }));
    expect(await screen.findByText(/Couldn.t save your call: ConnectError at 127.0.0.1:8730/)).toBeTruthy();
    for (const b of within(group).getAllByRole("button")) expect(b.getAttribute("aria-pressed")).toBe("false");
  });

  it("refetches when the sort changes", async () => {
    await renderPage();
    fireEvent.change(screen.getByLabelText("Sort"), { target: { value: "recent" } });
    await waitFor(() => expect(lastPageCall()).toContain("sort=recent"));
  });

  it("dedupes rows by slug across Radar batches", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { body: page({ tools: [tool(), tool({ slug: "two", name: "Second" })], week: null, next_cursor: null }) }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    await screen.findByRole("button", { name: /Second/ });
    expect(screen.getAllByRole("button", { name: /Orca/ }).filter((b) => b.dataset.testid === "radar-row")).toHaveLength(1);
  });
});

describe("Radar code-review fixes (specs 011/012)", () => {
  function onCall(slug: string, reply: Reply | Promise<Reply>) {
    routes.push((url) => (url === `/api/v1/radar/tools/${slug}/call` ? reply : undefined));
  }

  it.each(["https://", "http://exa mple.com/x"])("survives a malformed tool URL %s", async (url) => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ url, note: "still here" }) } });
    await renderPage(page({ tools: [tool({ url })] }));
    fireEvent.click(screen.getByTestId("radar-row"));
    expect(await screen.findByText("still here")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Open / })).toBeNull();
  });

  it("does not resend the call that is already set", async () => {
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ my_call: "trial" }) } });
    await renderPage(page({ tools: [tool({ my_call: "trial" })] }));
    fireEvent.click(screen.getByTestId("radar-row"));
    const group = await screen.findByRole("group", { name: "Your call" });
    fireEvent.click(within(group).getByRole("button", { name: "Trial" }));
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.some((u) => u.endsWith("/call"))).toBe(false);
  });

  it("never paints a late save onto another tool's panel", async () => {
    let resolve!: (r: Reply) => void;
    onCall("orca", new Promise<Reply>((r) => (resolve = r)));
    const herder = tool({ slug: "herder", name: "Herder", my_call: null });
    onTool("orca", { body: { state: "ok", detail: null, tool: detail({ my_call: null }) } });
    onTool("herder", { body: { state: "ok", detail: null, tool: detail({ slug: "herder", name: "Herder", my_call: null }) } });
    await renderPage(page({ tools: [tool({ my_call: null }), herder] }));
    fireEvent.click(screen.getAllByTestId("radar-row")[0]);
    const group = await screen.findByRole("group", { name: "Your call" });
    fireEvent.click(within(group).getByRole("button", { name: "Trial" }));
    fireEvent.click(screen.getAllByTestId("radar-row")[1]);
    const panel = screen.getByRole("complementary", { name: "Tool details" });
    await within(panel).findByRole("heading", { name: "Herder" });
    resolve({ body: { state: "ok", detail: null, tool: tool({ my_call: "trial" }) } });
    await new Promise((r) => setTimeout(r, 0));
    const herderGroup = within(panel).getByRole("group", { name: "Your call" });
    expect(within(herderGroup).getByRole("button", { name: "Trial" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("keeps fetching past an all-duplicate batch", async () => {
    const many = Array.from({ length: 10 }, (_, i) => tool({ slug: `t${i}`, name: `Tool${i}` }));
    onPage((url) => {
      if (url.includes("cursor=c2")) return { body: page({ tools: [tool({ slug: "new1", name: "Fresh" })], week: null, next_cursor: null }) };
      if (url.includes("cursor=c1")) return { body: page({ tools: [many[0], many[1]], week: null, next_cursor: "c2" }) };
      return { body: page({ tools: many, next_cursor: "c1" }) };
    });
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    expect(await screen.findByRole("button", { name: /Fresh/ })).toBeTruthy();
    expect(screen.getByText("11–11 of 11")).toBeTruthy();
  });
});
