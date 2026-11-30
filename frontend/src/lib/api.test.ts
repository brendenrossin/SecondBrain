import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, recordFeedClick } from "@/lib/api";

describe("recordFeedClick", () => {
  const fetchMock = vi.fn(() => Promise.resolve(new Response(null)));

  beforeEach(() => {
    fetchMock.mockClear();
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("prefers the beacon, called as a method on the navigator", () => {
    const nav = {
      sendBeacon: vi.fn(function (this: unknown) {
        return this === nav;
      }),
    };
    recordFeedClick(7, nav);
    expect(nav.sendBeacon).toHaveBeenCalledTimes(1);
    expect(nav.sendBeacon).toHaveBeenCalledWith("/api/v1/feed/7/click");
    expect(nav.sendBeacon.mock.contexts[0]).toBe(nav);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    ["returns false", { sendBeacon: vi.fn(() => false) }],
    ["is undefined", {} as Pick<Navigator, "sendBeacon">],
    [
      "throws",
      {
        sendBeacon: vi.fn(() => {
          throw new TypeError("Illegal invocation");
        }),
      },
    ],
  ])("falls back to a keepalive fetch when sendBeacon %s", (_label, nav) => {
    expect(() => recordFeedClick(7, nav)).not.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/feed/7/click", {
      method: "POST",
      keepalive: true,
    });
  });

  it("swallows a failing fetch", async () => {
    fetchMock.mockImplementationOnce(() => Promise.reject(new Error("offline")));
    expect(() => recordFeedClick(7, undefined)).not.toThrow();
    await Promise.resolve();
  });
});

describe("ApiError", () => {
  it("exposes FastAPI's detail", () => {
    const err = new ApiError(409, JSON.stringify({ detail: "already saved to Wiki/x.md" }));
    expect(err.status).toBe(409);
    expect(err.detail).toBe("already saved to Wiki/x.md");
    expect(err.message).toBe('API error 409: {"detail":"already saved to Wiki/x.md"}');
  });

  it("has no detail for a non-JSON body", () => {
    expect(new ApiError(500, "Internal Server Error").detail).toBeUndefined();
  });
});
