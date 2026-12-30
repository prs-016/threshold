import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { DataSourcesHud, DataSourcesPanel } from "./DataSourcesPanel";
import { dataSources } from "../../test/fixtures";

function wrap(ui) {
  return render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{ui}</MemoryRouter>);
}

describe("DataSourcesPanel", () => {
  it("lists each source with provider, metrics, status, last success and rows", () => {
    wrap(
      <DataSourcesPanel
        sources={dataSources.sources}
        dataMode="live"
        lastRefresh={dataSources.last_data_refresh}
      />
    );
    const rows = screen.getAllByTestId("source-row");
    expect(rows).toHaveLength(2);
    const crw = rows[0];
    expect(crw).toHaveTextContent("NOAA Coral Reef Watch 5km virtual stations");
    expect(crw).toHaveTextContent("Degree Heating Weeks");
    expect(within(crw).getByTestId("source-status")).toHaveTextContent("Live");
    expect(crw).toHaveTextContent("Dec 29, 2026");
    expect(crw).toHaveTextContent("1,200");
    expect(within(crw).getByRole("link")).toHaveAttribute("href", "https://coralreefwatch.noaa.gov/product/vs/data/");
    expect(screen.getByTestId("data-mode")).toHaveTextContent("Live");
  });

  it("never links a non-http URL and shows errors and missing rows plainly", () => {
    wrap(<DataSourcesPanel sources={dataSources.sources} dataMode="empty" />);
    const gdelt = screen.getAllByTestId("source-row")[1];
    expect(within(gdelt).queryByRole("link")).toBeNull();
    expect(within(gdelt).getByTestId("source-status")).toHaveTextContent("Error");
    expect(gdelt).toHaveTextContent("HTTP 429");
    expect(gdelt).toHaveTextContent("never");
    expect(gdelt).toHaveTextContent("—");
    expect(gdelt.textContent).not.toMatch(/null|undefined|NaN/);
    expect(screen.getByTestId("data-mode")).toHaveTextContent("Not loaded yet");
  });

  it("shows loading, error and empty states", () => {
    const { rerender } = wrap(<DataSourcesPanel sources={[]} loading />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading data sources");
    rerender(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <DataSourcesPanel sources={[]} error={new Error("down")} />
      </MemoryRouter>
    );
    expect(screen.getByRole("alert")).toBeInTheDocument();
    rerender(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <DataSourcesPanel sources={[]} ingestRunning />
      </MemoryRouter>
    );
    expect(screen.getByText("No data sources are registered on this backend.")).toBeInTheDocument();
    expect(screen.getByTestId("ingest-running")).toBeInTheDocument();
  });
});

describe("DataSourcesHud", () => {
  it("shows rows or the status label, the scored count and a link to /sources", () => {
    wrap(<DataSourcesHud sources={dataSources.sources} regionCount={8} scoredCount={5} lastRefresh="2026-12-29T06:00:00Z" />);
    const hud = screen.getByTestId("data-sources-hud");
    expect(hud).toHaveTextContent("1,200");
    expect(hud).toHaveTextContent("Error");
    expect(hud).toHaveTextContent("5 of 8 regions scored");
    expect(screen.getByRole("link", { name: /All sources/ })).toHaveAttribute("href", "/sources");
  });
});
