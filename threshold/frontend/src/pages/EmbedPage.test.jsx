import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { makeFetch, routes } from "../test/fixtures";

const { TopLevelRoutes } = await import("../App");

const summaries = {
  "/api/v1/regions/great_barrier_reef/summary": {
    id: "great_barrier_reef",
    name: "Great Barrier Reef",
    threshold_proximity_score: 8.4,
    alert_level: "critical",
    data_coverage: 0.62,
    data_as_of: "2026-12-28",
  },
  "/api/v1/regions/baltic_sea/summary": {
    id: "baltic_sea",
    name: "Baltic Sea",
    threshold_proximity_score: null,
    alert_level: "no_data",
    data_coverage: null,
    data_as_of: null,
  },
};

function renderAt(path) {
  const fetchMock = makeFetch({ ...routes, ...summaries });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <TopLevelRoutes />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("EmbedPage", () => {
  it("renders a compact card with no app chrome and only calls the summary endpoint", async () => {
    const fetchMock = renderAt("/embed/great_barrier_reef");
    expect(await screen.findByRole("heading", { name: "Great Barrier Reef" })).toBeInTheDocument();
    expect(screen.getByTestId("embed-score")).toHaveTextContent("8.4");
    expect(screen.getByTestId("embed-alert")).toHaveTextContent("Alert: Critical");
    expect(screen.getByTestId("embed-provenance")).toHaveTextContent("Data coverage 62%");
    expect(screen.getByTestId("embed-provenance")).toHaveTextContent("Data as of Dec 28, 2026");
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.queryByText(/Tour/)).not.toBeInTheDocument();
    const paths = fetchMock.mock.calls.map(([url]) => new URL(String(url), "http://localhost").pathname);
    expect(paths).toEqual(["/api/v1/regions/great_barrier_reef/summary"]);
    expect(screen.getByTestId("embed-page")).toHaveAttribute("data-theme", "light");
  });

  it("links to the full region page in a new tab with rel noopener", async () => {
    renderAt("/embed/great_barrier_reef");
    const link = await screen.findByRole("link", { name: /View on Threshold/ });
    expect(link).toHaveAttribute("href", `${window.location.origin}/region/great_barrier_reef`);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("supports ?theme=dark", async () => {
    renderAt("/embed/great_barrier_reef?theme=dark");
    await screen.findByRole("heading", { name: "Great Barrier Reef" });
    expect(screen.getByTestId("embed-page")).toHaveAttribute("data-theme", "dark");
  });

  it("shows No data for a region with nothing measured (never 0)", async () => {
    renderAt("/embed/baltic_sea");
    await screen.findByRole("heading", { name: "Baltic Sea" });
    expect(screen.getByTestId("embed-score")).toHaveTextContent("No data");
    expect(screen.getByTestId("embed-alert")).toHaveTextContent("Alert: No data");
    expect(screen.getByTestId("embed-provenance")).toHaveTextContent("Data coverage: No data");
    expect(screen.getByTestId("embed-provenance")).toHaveTextContent("Data as of No data");
  });

  it("says when the region does not exist", async () => {
    renderAt("/embed/atlantis");
    expect(await screen.findByTestId("embed-error")).toHaveTextContent("Region not found.");
  });

  it("other paths still render the full app with the navbar", async () => {
    renderAt("/sources");
    expect(await screen.findByRole("navigation")).toBeInTheDocument();
  });
});
