import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DemoBanner, { DEMO_BANNER_KEY, demoReasons, isSolanaDemo } from "./DemoBanner";
import { makeFetch, routes } from "../../test/fixtures";

const live = { status: "ok", db_connected: true, models_loaded: true, database: "postgresql", data_mode: "live" };

function renderBanner(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(<DemoBanner />);
  return fetchMock;
}

describe("DemoBanner", () => {
  it("shows when /health reports demo seed data", async () => {
    renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "demo_seed" } });
    const banner = await screen.findByTestId("demo-banner");
    expect(banner).toHaveTextContent("data is illustrative and no money moves");
    expect(banner).toHaveTextContent("seed data");
  });

  it("dismisses and remembers the choice in localStorage", async () => {
    renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "demo_seed" } });
    await screen.findByTestId("demo-banner");
    await userEvent.setup().click(screen.getByRole("button", { name: "Dismiss demo notice" }));
    expect(screen.queryByTestId("demo-banner")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(DEMO_BANNER_KEY)).toBe("1");
  });

  it("stays hidden, with no fetch, once dismissed", async () => {
    window.localStorage.setItem(DEMO_BANNER_KEY, "1");
    const fetchMock = renderBanner({ ...routes, "/api/v1/health": { ...live, data_mode: "demo_seed" } });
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
});

describe("demoReasons", () => {
  it("returns null without a health response", () => {
    expect(demoReasons({ health: null, transparency: null, hasStripe: false })).toBeNull();
  });

  it("is empty when data, Stripe and Solana are all live", () => {
    expect(demoReasons({ health: live, transparency: { ledger_mode: "program" }, hasStripe: true })).toEqual([]);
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
