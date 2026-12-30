import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import BacktestPage from "./BacktestPage";
import { makeFetch } from "../test/fixtures";

// Shapes follow backend/services/backtest.py (values are test data).
const crossing = (threshold, first, lead) => ({
  threshold,
  crossed: first != null,
  first_crossed: first,
  lead_days: lead,
  above_at_window_start: false,
});

const gbr = {
  case_id: "gbr_2016",
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  event_name: "Great Barrier Reef mass bleaching (2016)",
  onset_date: "2016-03-01",
  event_end_date: "2016-03-05",
  window_start: "2016-02-25",
  window_days: 5,
  date_precision: "month",
  onset_basis: "Aerial surveys.",
  source: "GBRMPA report",
  source_url: null,
  days_expected: 10,
  days_with_data: 10,
  status: "ok",
  message: null,
  watch: crossing(5, "2016-02-26", 4),
  critical: crossing(7, "2016-02-28", 2),
  peak_dhw: 9.5,
  peak_dhw_date: "2016-03-04",
  mean_coverage: 0.68,
};
const days = ["2016-02-25", "2016-02-26", "2016-02-27", "2016-02-28", "2016-02-29", "2016-03-01", "2016-03-02", "2016-03-03", "2016-03-04", "2016-03-05"];
const gbrDetail = {
  ...gbr,
  series: days.map((date, i) => ({ date, score: 4 + i * 0.6, dhw: i, baa: 2, sst_anomaly: 1, coverage: 0.68 })),
};
const cor = {
  ...gbr,
  case_id: "cor_2010",
  region_id: "coral_triangle",
  region_name: "Coral Triangle",
  event_name: "Southeast Asia coral bleaching (2010)",
  status: "no_history",
  message: "The stored Coral Reef Watch history has no days in this window for this region.",
  watch: crossing(5, null, null),
  critical: crossing(7, null, null),
  peak_dhw: null,
  peak_dhw_date: null,
  mean_coverage: null,
  days_with_data: 0,
};

function list(over) {
  return {
    history_available: true,
    history_fetched_at: "2026-12-30T00:00:00Z",
    history_rows: 10,
    window_days: 180,
    watch_score: 5,
    critical_score: 7,
    method: "Test method.",
    message: null,
    cases: [gbr, cor],
    not_backtested: [{ case_id: "gom_2017", reason: "A hypoxia event." }],
    ...over,
  };
}

function renderPage(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <BacktestPage />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("BacktestPage", () => {
  it("shows the empty state when no history is stored, and fetches no case series", async () => {
    const fetchMock = renderPage({
      "/api/v1/backtest/cases": list({
        history_available: false,
        history_rows: 0,
        history_fetched_at: null,
        cases: [{ ...gbr, ...cor, case_id: "gbr_2016", status: "no_history" }],
      }),
    });
    expect(await screen.findByText("Run the backtest ingest")).toBeInTheDocument();
    expect(screen.getAllByText("No data").length).toBeGreaterThan(0);
    expect(screen.queryByTestId("backtest-chart")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([u]) => new URL(u, "http://x").pathname)).toEqual(["/api/v1/backtest/cases"]);
  });

  it("renders lead times, peak DHW and the chart with onset and crossing markers", async () => {
    renderPage({ "/api/v1/backtest/cases": list(), "/api/v1/backtest/cases/gbr_2016": gbrDetail });
    const card = (await screen.findByRole("heading", { name: gbr.event_name })).closest("article");
    expect(within(card).getByText("4 days before onset")).toBeInTheDocument();
    expect(within(card).getByText("2 days before onset")).toBeInTheDocument();
    expect(within(card).getByText("9.5 °C-weeks")).toBeInTheDocument();
    const chart = await within(card).findByTestId("backtest-chart");
    expect(within(chart).getByTestId("onset-line")).toBeInTheDocument();
    expect(within(chart).getByTestId("marker-watch")).toBeInTheDocument();
    expect(within(chart).getByTestId("marker-critical")).toBeInTheDocument();
    expect(within(chart).getByTestId("score-line").getAttribute("d")).toMatch(/^M[\d.]+,[\d.]+( L[\d.]+,[\d.]+){9}$/);

    const missing = screen.getByRole("heading", { name: cor.event_name }).closest("article");
    expect(within(missing).getByText(/no days in this window/)).toBeInTheDocument();
    expect(within(missing).queryByTestId("backtest-chart")).not.toBeInTheDocument();
    expect(within(missing).getAllByText("No data").length).toBeGreaterThanOrEqual(3);

    expect(screen.queryByText("Run the backtest ingest")).not.toBeInTheDocument();
    expect(screen.getByText(/A hypoxia event/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|undefined/);
  });

  it("shows an error when the API fails", async () => {
    renderPage({});
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be loaded");
  });
});
