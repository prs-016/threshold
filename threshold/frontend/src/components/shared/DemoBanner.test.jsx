import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import DemoBanner, { DEMO_BANNER_KEY, dataNotice, demoReasons, isSolanaDemo } from "./DemoBanner";
import { makeFetch, routes } from "../../test/fixtures";

const live = { status: "ok", db_connected: true, models_loaded: true, database: "postgresql", data_mode: "live" };
// Transparency payload with a real devnet program: Solana is not in demo.
const programLedger = { ...routes["/api/v1/fund/transparency"], ledger_mode: "program" };

function renderBanner(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <DemoBanner />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("DemoBanner", () => {
  it('says "Data not loaded yet" when data_mode is empty, with the payments line separate', async () => {
    renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "empty" } });
    const banner = await screen.findByTestId("demo-banner");
    expect(screen.getByTestId("data-notice")).toHaveTextContent("Data not loaded yet");
    expect(screen.getByRole("link", { name: "See data sources" })).toHaveAttribute("href", "/sources");
    // No VITE_STRIPE key in tests and no signer: both payment rails are in demo.
    expect(screen.getByTestId("payments-notice")).toHaveTextContent("no money moves (Stripe in demo, Solana ledger in demo)");
    expect(banner).not.toHaveTextContent("illustrative");
  });

  it('says "Data is more than 2 days old" when data_mode is stale', async () => {
    renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "stale" } });
    expect(await screen.findByTestId("data-notice")).toHaveTextContent("Data is more than 2 days old");
  });

  it("shows no data notice when data is live, only the payments line", async () => {
    renderBanner({ ...routes, "/api/v1/health": live });
    await screen.findByTestId("payments-notice");
    expect(screen.queryByTestId("data-notice")).not.toBeInTheDocument();
  });

  it("dismisses and remembers the choice in localStorage", async () => {
    renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "empty" } });
    await screen.findByTestId("demo-banner");
    await userEvent.setup().click(screen.getByRole("button", { name: "Dismiss notice" }));
    expect(screen.queryByTestId("demo-banner")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(DEMO_BANNER_KEY)).toBe("1");
  });

  it("stays hidden, with no fetch, once dismissed", async () => {
    window.localStorage.setItem(DEMO_BANNER_KEY, "1");
    const fetchMock = renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "empty" } });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("demo-banner")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("stays hidden when /health does not answer", async () => {
    const fetchMock = renderBanner(routes); // no /api/v1/health route -> 404
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("demo-banner")).not.toBeInTheDocument();
  });

  it("shows only the Stripe reason when data is live and Solana runs the program", async () => {
    renderBanner({ ...routes, "/api/v1/health": live, "/api/v1/fund/transparency": programLedger });
    expect(await screen.findByTestId("payments-notice")).toHaveTextContent("(Stripe in demo)");
  });
});

describe("dataNotice", () => {
  it("maps data_mode to the banner text", () => {
    expect(dataNotice({ data_mode: "empty" })).toBe("Data not loaded yet");
    expect(dataNotice({ data_mode: "stale" })).toBe("Data is more than 2 days old");
    expect(dataNotice({ data_mode: "live" })).toBeNull();
    expect(dataNotice(null)).toBeNull();
  });
});

describe("demoReasons", () => {
  it("returns null without a health response", () => {
    expect(demoReasons({ health: null, transparency: null, hasStripe: false })).toBeNull();
  });

  it("is empty when Stripe and Solana are both live", () => {
    expect(demoReasons({ health: live, transparency: { ledger_mode: "program" }, hasStripe: true })).toEqual([]);
  });

  it("no longer flags data as demo: data freshness is the data notice's job", () => {
    expect(demoReasons({ health: { ...live, data_mode: "empty" }, transparency: { ledger_mode: "memo" }, hasStripe: true })).toEqual([]);
  });

  it("flags Stripe and Solana demo modes", () => {
    expect(demoReasons({ health: live, transparency: { ledger_mode: "mock" }, hasStripe: false })).toEqual([
      "Stripe in demo",
      "Solana ledger in demo",
    ]);
  });

  it("treats a transparency payload with no signer as Solana demo when ledger_mode is absent", () => {
    expect(isSolanaDemo({ signer: null })).toBe(true);
    expect(isSolanaDemo({ signer: "Fund1111" })).toBe(false);
    expect(isSolanaDemo({ ledger_mode: "memo" })).toBe(false);
    expect(isSolanaDemo(null)).toBe(false);
  });
});
