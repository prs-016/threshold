import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import BriefPage from "./BriefPage";
import { gbrBrief } from "../components/WeeklyBrief/briefFixture";
import { makeFetch } from "../test/fixtures";

const ROUTER = { v7_startTransition: true, v7_relativeSplatPath: true };

function renderPage(table) {
  vi.stubGlobal("fetch", makeFetch(table));
  return render(
    <MemoryRouter future={ROUTER}>
      <BriefPage />
    </MemoryRouter>
  );
}

describe("BriefPage", () => {
  it("lists every region with its newest brief", async () => {
    renderPage({
      "/api/v1/briefs/latest": [
        { region_id: "baltic_sea", region_name: "Baltic Sea", brief: null },
        { region_id: "great_barrier_reef", region_name: "Great Barrier Reef", brief: gbrBrief },
      ],
    });
    expect(screen.getByRole("heading", { name: "This week" })).toBeInTheDocument();
    const cards = await screen.findAllByTestId("brief-card");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]).getByText("No brief stored for this region yet.")).toBeInTheDocument();
    expect(within(cards[1]).getByRole("link", { name: "Great Barrier Reef" })).toHaveAttribute(
      "href",
      "/region/great_barrier_reef"
    );
    expect(within(cards[1]).getByTestId("weekly-brief-text")).toHaveTextContent("6.42 of 10");
    expect(within(cards[1]).getByRole("link", { name: /Reef heat stress grows/ })).toHaveAttribute(
      "href",
      "https://example.org/a"
    );
    expect(screen.getByText(/Newest week: 2026-W52/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|undefined|null/);
  });

  it("explains how briefs get written when none are stored", async () => {
    renderPage({ "/api/v1/briefs/latest": [{ region_id: "baltic_sea", region_name: "Baltic Sea", brief: null }] });
    expect(await screen.findByTestId("briefs-empty")).toHaveTextContent("POST /api/v1/admin/briefs/generate");
  });

  it("shows an error when the API fails", async () => {
    renderPage({});
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be loaded");
  });
});

describe("navigation to /brief", () => {
  it("the navbar links to This week", async () => {
    const { default: Navbar } = await import("../components/shared/Navbar");
    render(
      <MemoryRouter future={ROUTER} initialEntries={["/brief"]}>
        <Navbar />
      </MemoryRouter>
    );
    expect(screen.getByRole("link", { name: /This week/ })).toHaveAttribute("href", "/brief");
  });
});
