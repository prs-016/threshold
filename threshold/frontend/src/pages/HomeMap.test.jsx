import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import { makeFetch, routes } from "../test/fixtures";
import { createGlobeMock } from "../test/globeMock";
import { historyDay, mapLayersPayload } from "../test/mapFixtures";

const globe = createGlobeMock();
vi.mock("globe.gl", () => ({ default: (...args) => globe.factory(...args) }));

const { AppRoutes } = await import("../App");

function renderHome() {
  return render(
    <MemoryRouter initialEntries={["/"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
    </MemoryRouter>
  );
}

const withMap = {
  ...routes,
  "/api/v1/map/layers": mapLayersPayload,
  "/api/v1/map/history": (url) => historyDay(url.searchParams.get("date")),
};

beforeEach(() => {
  vi.stubGlobal("fetch", makeFetch(withMap));
});

describe("Home: everything on the map", () => {
  it("shows the layer panel and opens an item's details with links", async () => {
    const user = userEvent.setup();
    renderHome();
    const panel = await screen.findByRole("region", { name: "Map layers" });
    expect(await within(panel).findByRole("checkbox", { name: /Open funding rounds/ })).toBeChecked();
    await waitFor(() => expect(globe.factory).toHaveBeenCalled());

    await user.click(within(panel).getAllByText("List 1 item")[0]); // funding rounds
    await user.click(within(panel).getByRole("button", { name: "Reef heat response" }));
    const details = await screen.findByRole("region", { name: "Reef heat response" });
    expect(within(details).getByText("$75k")).toBeInTheDocument();
    expect(within(details).getByRole("link", { name: "Funding round" })).toHaveAttribute("href", "/impact/round_gbr");
    expect(within(details).getByRole("link", { name: /Region: Great Barrier Reef/ })).toHaveAttribute("href", "/region/great_barrier_reef");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Reef heat response" })).not.toBeInTheDocument();
  });

  it("offers the history slider when history is stored and fetches the chosen day", async () => {
    const fetchMock = makeFetch(withMap);
    vi.stubGlobal("fetch", fetchMock);
    renderHome();
    await screen.findByRole("region", { name: "Map layers" });
    await userEvent.setup().click(await screen.findByRole("checkbox", { name: "Show score history on the globe" }));
    expect(screen.getByRole("slider")).toHaveAttribute("aria-valuetext", "Jan 31, 2016");
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/v1/map/history?date=2016-01-31"))).toBe(true)
    );
    expect(await screen.findByText("Jan 31, 2016: 1 of 2 regions have a stored score.")).toBeInTheDocument();
  });

  it("keeps working with No data when the API is down", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    renderHome();
    expect(await screen.findByText("Climate Crisis Intelligence")).toBeInTheDocument();
    const panel = await screen.findByRole("region", { name: "Map layers" });
    expect(await within(panel).findByText(/^No data: the map layers could not be loaded/)).toBeInTheDocument();
    await waitFor(() => expect(globe.factory).toHaveBeenCalled());
    expect(screen.queryByText(/could not start/)).not.toBeInTheDocument();
  });
});
