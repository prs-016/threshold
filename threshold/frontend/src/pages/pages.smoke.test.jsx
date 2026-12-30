import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { makeFetch, routes } from "../test/fixtures";
import { createGlobeMock } from "../test/globeMock";

const globe = createGlobeMock();
vi.mock("globe.gl", () => ({ default: (...args) => globe.factory(...args) }));

const { AppRoutes } = await import("../App");

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.stubGlobal("fetch", makeFetch(routes));
});

describe("page smoke tests (fetch mocked with backend-shaped data)", () => {
  it("Home renders the HUD and starts the globe", async () => {
    renderAt("/");
    expect(await screen.findByText("Climate Crisis Intelligence")).toBeInTheDocument();
    expect(await screen.findByText("Great Barrier Reef")).toBeInTheDocument(); // critical anomaly badge
    await waitFor(() => expect(globe.factory).toHaveBeenCalled());
    expect(screen.queryByText(/could not start/)).not.toBeInTheDocument();
    expect(await screen.findByText("CalCOFI")).toBeInTheDocument();
  });

  it("Home destroys the globe on unmount", async () => {
    const before = globe.calls.destructor;
    const { unmount } = renderAt("/");
    await waitFor(() => expect(globe.factory).toHaveBeenCalled());
    await screen.findByText("Climate Crisis Intelligence");
    await new Promise((r) => setTimeout(r, 0));
    unmount();
    expect(globe.calls.destructor).toBeGreaterThan(before);
  });

  it("Triage renders rows from /triage", async () => {
    renderAt("/triage");
    expect(await screen.findByRole("heading", { name: "Triage Queue" })).toBeInTheDocument();
    expect(await screen.findByText("Gulf of Mexico")).toBeInTheDocument();
    expect(screen.getByText("2 Regions")).toBeInTheDocument();
  });

  it("Region page renders the brief", async () => {
    renderAt("/region/great_barrier_reef");
    expect(await screen.findByRole("heading", { name: "Great Barrier Reef" })).toBeInTheDocument();
    expect(await screen.findByText("Critical")).toBeInTheDocument(); // alert_level string
  });

  it("Counterfactual page renders cases with *_usd costs", async () => {
    renderAt("/counterfactual");
    expect(await screen.findByRole("heading", { name: "Counterfactual timeline" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "2016 mass bleaching" })).toBeInTheDocument();
    expect((await screen.findAllByText("$40.0M")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("$600.0M").length).toBeGreaterThan(0);
  });

  it("Funding gap page renders the radar and fetches /funding/gap once", async () => {
    const fetchMock = makeFetch(routes);
    vi.stubGlobal("fetch", fetchMock);
    renderAt("/funding-gap");
    expect(await screen.findByRole("heading", { name: "The Funding Gap Radar" })).toBeInTheDocument();
    expect(await screen.findByText("2 Regions")).toBeInTheDocument();
    const gapCalls = fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/funding/gap"));
    expect(gapCalls).toHaveLength(1);
  });

  it("Fund page renders open rounds and the ledger", async () => {
    renderAt("/fund");
    expect(await screen.findByRole("heading", { name: "THRESHOLD FUND" })).toBeInTheDocument();
    expect(await screen.findByText("Reef heat response")).toBeInTheDocument();
    expect(await screen.findByText("$50 USDC")).toBeInTheDocument();
  });

  it("unknown routes redirect home", async () => {
    renderAt("/does-not-exist");
    expect(await screen.findByText("Climate Crisis Intelligence")).toBeInTheDocument();
  });
  it("Ledger page is routed and linked in the nav", async () => {
    renderAt("/ledger");
    expect(await screen.findByRole("heading", { name: "Transparency ledger" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ledger/ })).toHaveAttribute("href", "/ledger");
    expect(await screen.findAllByTestId("ledger-row")).toHaveLength(2); // falls back to /fund/transactions
  });
});
