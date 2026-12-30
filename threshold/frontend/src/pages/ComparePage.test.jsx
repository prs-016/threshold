import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";

import { makeFetch, regions, routes } from "../test/fixtures";

const { AppRoutes } = await import("../App");

const gulfDetail = {
  ...regions[1],
  trend_summary: null,
  latest_sst_c: null,
  latest_sst_anomaly: -0.3,
  latest_o2_current: 3.1,
  latest_chlorophyll_anomaly: null,
  active_situation_reports: null,
  latest_co2_ppm: 425.1,
  latest_dhw: 0,
  latest_bleaching_alert: null,
  latest_nitrate_anomaly: null,
  latest_hotspot: null,
  latest_conflict_index: null,
  data_source: "open_meteo_marine",
  fetched_at: null,
};

const table = {
  ...routes,
  "/api/v1/regions/gulf_of_mexico": gulfDetail,
  "/api/v1/regions/gulf_of_mexico/stress-signals": [
    { date: "2026-11-15", threshold_proximity_score: 5.9, sst_anomaly: -0.3, dhw_current: 0 },
  ],
};

let currentSearch = "";
function LocationProbe() {
  const loc = useLocation();
  currentSearch = loc.search;
  return null;
}

function renderAt(path, routeTable = table) {
  vi.stubGlobal("fetch", makeFetch(routeTable));
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
      <LocationProbe />
    </MemoryRouter>
  );
}

beforeEach(() => {
  currentSearch = "";
});

describe("ComparePage", () => {
  it("shows side-by-side cards for the regions in the URL, with No data for missing values", async () => {
    renderAt("/compare?regions=great_barrier_reef,baltic_sea");
    const gbr = await screen.findByTestId("compare-card-great_barrier_reef");
    await within(gbr).findByText("8.4");
    expect(within(gbr).getByText("Critical")).toBeInTheDocument();
    expect(within(gbr).getByText("62%")).toBeInTheDocument();
    expect(within(gbr).getByText("Dec 28, 2026")).toBeInTheDocument();
    expect(within(gbr).getByText("120 days")).toBeInTheDocument();
    expect(within(gbr).getByText("$9.0M")).toBeInTheDocument();
    expect(within(gbr).getByText("+1.60 °C")).toBeInTheDocument();
    expect(within(gbr).getByText("6.2 °C-wks")).toBeInTheDocument();
    expect(within(gbr).getByText("425.1 ppm")).toBeInTheDocument();
    // O2/chlorophyll rows only appear when some region measures them.
    expect(within(gbr).queryByText("Dissolved oxygen")).not.toBeInTheDocument();

    const baltic = await screen.findByTestId("compare-card-baltic_sea");
    await waitFor(() => expect(within(baltic).getAllByText("No data").length).toBeGreaterThanOrEqual(7));
    expect(within(baltic).getByText("$3.0M")).toBeInTheDocument(); // funding gap is a real value
    expect(within(baltic).queryByText("0.0")).not.toBeInTheDocument();
  });

  it("overlays the score trajectories with a legend and names regions without history", async () => {
    renderAt("/compare?regions=great_barrier_reef,baltic_sea");
    const legend = await screen.findByTestId("compare-legend");
    await waitFor(() => expect(screen.getByTestId("compare-line-great_barrier_reef")).toBeInTheDocument());
    expect(within(legend).getByText("Great Barrier Reef")).toBeInTheDocument();
    expect(within(legend).getByText("(No data)")).toBeInTheDocument();
    expect(screen.queryByTestId("compare-line-baltic_sea")).not.toBeInTheDocument();
  });

  it("says so when no selected region has history", async () => {
    renderAt("/compare?regions=baltic_sea,gulf_of_mexico", {
      ...table,
      "/api/v1/regions/gulf_of_mexico/stress-signals": [],
    });
    expect(await screen.findByTestId("compare-chart-empty")).toHaveTextContent("No measured threshold score history");
  });

  it("keeps the URL in sync with the picker and caps the selection at four", async () => {
    const user = userEvent.setup();
    renderAt("/compare");
    expect(await screen.findByTestId("compare-hint")).toHaveTextContent("Pick at least two regions");
    await user.click(await screen.findByRole("checkbox", { name: "Great Barrier Reef" }));
    expect(currentSearch).toBe("?regions=great_barrier_reef");
    expect(screen.getByTestId("compare-hint")).toHaveTextContent("one more");
    await user.click(screen.getByRole("checkbox", { name: "Gulf of Mexico" }));
    expect(decodeURIComponent(currentSearch)).toBe("?regions=great_barrier_reef,gulf_of_mexico");
    await screen.findByTestId("compare-card-gulf_of_mexico");
    // Gulf measures oxygen, so the optional row appears for both cards.
    await waitFor(() => expect(screen.getAllByText("Dissolved oxygen").length).toBe(2));
    await user.click(screen.getByRole("checkbox", { name: "Great Barrier Reef" }));
    expect(currentSearch).toBe("?regions=gulf_of_mexico");
  });

  it("disables more picks once four regions are selected", async () => {
    const many = [
      ...regions,
      { ...regions[0], id: "r4", name: "Region Four" },
      { ...regions[0], id: "r5", name: "Region Five" },
    ];
    renderAt("/compare?regions=great_barrier_reef,gulf_of_mexico,baltic_sea,r4", { ...table, "/api/v1/regions": many });
    const fifth = await screen.findByRole("checkbox", { name: "Region Five" });
    expect(fifth).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Region Four" })).toBeChecked();
  });

  it("drops ids that are not monitored regions", async () => {
    renderAt("/compare?regions=great_barrier_reef,atlantis,baltic_sea");
    expect(await screen.findByText(/Not a monitored region, left out: atlantis/)).toBeInTheDocument();
    expect(screen.queryByTestId("compare-card-atlantis")).not.toBeInTheDocument();
  });

  it("table view shows the same values as tables", async () => {
    const user = userEvent.setup();
    renderAt("/compare?regions=great_barrier_reef,baltic_sea");
    await screen.findByTestId("compare-card-great_barrier_reef");
    await user.click(screen.getByRole("button", { name: "Table" }));
    expect(screen.getByRole("button", { name: "Table" })).toHaveAttribute("aria-pressed", "true");
    const t = await screen.findByTestId("compare-table");
    await within(t).findByText("8.4");
    expect(within(t).getByRole("columnheader", { name: "Baltic Sea" })).toBeInTheDocument();
    const series = screen.getByTestId("compare-series-table");
    expect(within(series).getByText("Dec 1, 2026")).toBeInTheDocument();
    expect(within(series).getAllByText("No data").length).toBeGreaterThan(0);
    expect(screen.queryByTestId("compare-chart")).not.toBeInTheDocument();
  });

  it("switching the chart metric redraws from that signal", async () => {
    const user = userEvent.setup();
    renderAt("/compare?regions=great_barrier_reef,baltic_sea");
    await screen.findByTestId("compare-line-great_barrier_reef");
    await user.selectOptions(screen.getByRole("combobox", { name: "Chart metric" }), "dhw_current");
    expect(screen.getByText("Degree heating weeks over time")).toBeInTheDocument();
  });

  it("has a Compare link in the navbar", async () => {
    renderAt("/compare");
    expect(await screen.findByRole("link", { name: /Compare/ })).toHaveAttribute("href", "/compare");
  });
});
