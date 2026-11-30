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

  it("renders null values as placeholders", async () => {
    await renderPage(page({ tools: [tool({ maturity: null, my_call: null, kind: null })] }));
    const row = screen.getByRole("button", { name: /Orca/ });
    expect(within(row).getByText("unknown")).toBeTruthy();
    expect(within(row).getAllByText("—")).toHaveLength(2);
  });

  it("groups the last 7 days of changes", async () => {
    const herder = tool({ slug: "herder", name: "Herder" });
    await renderPage(
      page({ week: week({ new: [herder], jumps: [{ tool: tool(), from_level: "hot", to_level: "established", at: "x" }] }) })
    );
    const section = screen.getByRole("heading", { name: "Last 7 days" }).closest("section")!;
    expect(within(section).getByText("Herder")).toBeTruthy();
    expect(within(section).getByText("Orca → established")).toBeTruthy();
    expect(within(section).getByText("New")).toBeTruthy();
    expect(within(section).getByText("Jumps")).toBeTruthy();
  });

  it("hides an empty week", async () => {
    await renderPage(page({ week: week() }));
    expect(screen.queryByRole("heading", { name: "Last 7 days" })).toBeNull();
  });

  it("shows a short notice for a failed week, and still the tools", async () => {
    await renderPage(page({ week: null, week_detail: "non-JSON body from /v1/changes" }));
    expect(screen.getByText(/Last 7 days couldn.t be loaded/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
  });

  it.each([
    ["maturity chip", () => fireEvent.click(screen.getByRole("button", { name: "rising" })), "maturity=rising"],
    ["my-call chip", () => fireEvent.click(screen.getByRole("button", { name: "trial", pressed: false })), "status=trial"],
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
    fireEvent.click(screen.getByRole("button", { name: "rising" }));
    await waitFor(() => expect(lastPageCall()).toContain("maturity=rising"));
    fireEvent.click(screen.getByRole("button", { name: "trial", pressed: false }));
    await waitFor(() => expect(lastPageCall()).toContain("status=trial"));
    expect(lastPageCall()).toContain("maturity=rising");
  });

  it("keeps the filters on Load more and appends", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { body: page({ tools: [tool({ slug: "two", name: "Second" })], week: null, next_cursor: null }) }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: "hot", pressed: false }));
    await waitFor(() => expect(lastPageCall()).toContain("maturity=hot"));
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    await screen.findByRole("button", { name: /Second/ });
    expect(lastPageCall()).toContain("maturity=hot");
    expect(lastPageCall()).toContain("cursor=c1");
    const rows = screen.getAllByRole("button", { expanded: false });
    expect(rows.map((r) => r.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Orca")]));
    const names = rows.map((r) => r.textContent ?? "");
    expect(names.findIndex((n) => n.includes("Orca"))).toBeLessThan(names.findIndex((n) => n.includes("Second")));
  });

  it("replaces the rows when a filter changes after Load more", async () => {
    onPage((url) => {
      if (url.includes("maturity=established")) return { body: page({ tools: [tool({ slug: "z", name: "Zed" })] }) };
      if (url.includes("cursor=c1")) return { body: page({ tools: [tool({ slug: "two", name: "Second" })], next_cursor: null }) };
      return { body: page({ next_cursor: "c1" }) };
    });
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    await screen.findByRole("button", { name: /Second/ });
    fireEvent.click(screen.getByRole("button", { name: "established" }));
    await screen.findByRole("button", { name: /Zed/ });
    expect(screen.queryByRole("button", { name: /Orca/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Second/ })).toBeNull();
  });

  it("shows no Load more without a cursor", async () => {
    await renderPage(page({ next_cursor: null }));
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("keeps the rows and offers a reload on a bad cursor", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { status: 422, body: { detail: "invalid cursor; reload the page" } }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    await screen.findByText("invalid cursor; reload the page");
    expect(screen.getByRole("button", { name: /Orca/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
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
    fireEvent.click(await screen.findByRole("button", { name: "hot", pressed: false }));
    fireEvent.click(screen.getByRole("button", { name: "rising" }));
    await screen.findByRole("button", { name: /Riser/ });
    slowHot.resolve({ body: page({ tools: [tool({ slug: "h", name: "Stale" })] }) });
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("button", { name: /Stale/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Riser/ })).toBeTruthy();
  });

  it("sends Load more once while a page is in flight", async () => {
    const slowMore = deferred();
    onPage((url) => (url.includes("cursor=c1") ? slowMore.promise : { body: page({ next_cursor: "c1" }) }));
    render(<RadarPage />);
    const more = await screen.findByRole("button", { name: "Load more" });
    fireEvent.click(more);
    fireEvent.click(more);
    slowMore.resolve({ body: page({ tools: [tool({ slug: "two", name: "Second" })], week: null, next_cursor: null }) });
    await screen.findByRole("button", { name: /Second/ });
    expect(calls.filter((u) => u.includes("cursor=c1"))).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Second/ })).toHaveLength(1);
  });

  it("hides Load more while a new first page loads", async () => {
    const slowHot = deferred();
    onPage((url) => (url.includes("maturity=hot") ? slowHot.promise : { body: page({ next_cursor: "c1" }) }));
    render(<RadarPage />);
    await screen.findByRole("button", { name: "Load more" });
    fireEvent.click(screen.getByRole("button", { name: "hot", pressed: false }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Load more" })).toBeNull());
    slowHot.resolve({ body: page({ tools: [tool({ slug: "h", name: "Hotter" })], next_cursor: "c2" }) });
    await screen.findByRole("button", { name: /Hotter/ });
    expect(screen.getByRole("button", { name: "Load more" })).toBeTruthy();
    expect(calls.some((u) => u.includes("cursor=c1"))).toBe(false);
  });

  it("explains a Radar failure on a follow-up page", async () => {
    onPage((url) =>
      url.includes("cursor=c1")
        ? { body: page({ state: "unavailable", detail: "ConnectError at 127.0.0.1:8730", tools: [], week: null }) }
        : { body: page({ next_cursor: "c1" }) }
    );
    render(<RadarPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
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
    fireEvent.click(screen.getAllByRole("button", { expanded: false })[0]);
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
