import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/components/chat/ConversationList", () => ({ ConversationList: () => null }));

const { Sidebar } = await import("@/components/layout/Sidebar");
const { MobileNav } = await import("@/components/layout/MobileNav");

afterEach(cleanup);

function hrefs(): string[] {
  return screen.getAllByRole("link").map((a) => a.getAttribute("href") ?? "");
}

describe("Radar navigation (spec 010)", () => {
  it("Sidebar links to /radar directly after Feed", () => {
    render(<Sidebar />);
    expect(screen.getByRole("link", { name: /Radar/ }).getAttribute("href")).toBe("/radar");
    const links = hrefs();
    expect(links[links.indexOf("/feed") + 1]).toBe("/radar");
  });

  it("MobileNav links to /radar after Feed under More, not as a primary tab", () => {
    render(<MobileNav />);
    expect(hrefs()).not.toContain("/radar");
    fireEvent.click(screen.getByRole("button", { name: /More/ }));
    expect(screen.getByRole("link", { name: /Radar/ }).getAttribute("href")).toBe("/radar");
    const links = hrefs();
    expect(links[links.indexOf("/feed") + 1]).toBe("/radar");
  });
});
