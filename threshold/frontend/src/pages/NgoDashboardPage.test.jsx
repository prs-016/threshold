import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import NgoDashboardPage from "./NgoDashboardPage";
import { makeFetch, regions } from "../test/fixtures";
import { ed25519FromSeed } from "../test/ed25519";
import { dashboard, ngoPrivate } from "../test/ngoFixtures";
import { NGO_SESSION_KEY, setNgoSession } from "../utils/ngo";
import { base58Encode } from "../utils/solanaWallet";

const NONCE = { nonce: "nonce-xyz-789", issued: "2026-12-30T10:00:00.000Z", expires_at: "x", registration_format: "", signin_format: "" };
const future = () => new Date(Date.now() + 10 * 60_000).toISOString();

function mockWallet(seed = 6) {
  const key = ed25519FromSeed(seed);
  const pubkey = base58Encode(key.publicKey);
  const provider = {
    connect: vi.fn(async () => ({ publicKey: { toString: () => pubkey } })),
    signMessage: vi.fn(async (bytes) => ({ signature: key.sign(bytes) })),
    signTransaction: vi.fn(),
  };
  vi.stubGlobal("solana", provider);
  return { pubkey, provider };
}

function renderPage(table, { status } = {}) {
  const base = makeFetch(table);
  const fetchMock = vi.fn(async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, "http://localhost");
    if (status?.[url.pathname]) {
      return new Response(JSON.stringify({ detail: "session expired; sign in again" }), { status: status[url.pathname], headers: { "Content-Type": "application/json" } });
    }
    return base(input, init);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <NgoDashboardPage />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("NgoDashboardPage", () => {
  it("signs in by signing a nonce, keeps the token in sessionStorage and shows the dashboard", async () => {
    const { pubkey, provider } = mockWallet();
    const fetchMock = renderPage({
      "/api/v1/regions": regions,
      "/api/v1/ngos/nonce": NONCE,
      "/api/v1/ngos/session": (_url, init) => {
        const body = JSON.parse(init.body);
        expect(body).toMatchObject({ wallet: pubkey, nonce: NONCE.nonce, issued: NONCE.issued });
        return { token: "v1.session.token", token_type: "bearer", expires_at: future(), ngo: ngoPrivate };
      },
      "/api/v1/ngos/me/dashboard": dashboard,
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Sign in with wallet/ }));
    expect(await screen.findByRole("heading", { name: "World Wildlife Fund" })).toBeInTheDocument();
    expect(new TextDecoder().decode(provider.signMessage.mock.calls[0][0])).toBe(
      `THRESHOLD NGO sign-in\nwallet:${pubkey}\nnonce:${NONCE.nonce}\nissued:${NONCE.issued}`
    );
    expect(JSON.parse(window.sessionStorage.getItem(NGO_SESSION_KEY)).token).toBe("v1.session.token");
    expect(window.localStorage.length).toBe(0);
    const dashCall = fetchMock.mock.calls.find(([u]) => String(u).endsWith("/api/v1/ngos/me/dashboard"));
    expect(dashCall[1].headers.Authorization).toBe("Bearer v1.session.token");
    for (const [u] of fetchMock.mock.calls) expect(String(u)).not.toContain("v1.session.token");
  });

  it("shows donations with receipt links, totals, regions, alerts and the profile form", async () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: ngoPrivate.id });
    renderPage({ "/api/v1/regions": regions, "/api/v1/ngos/me/dashboard": dashboard });
    expect(await screen.findByTestId("ngo-status")).toHaveTextContent("Verified");
    expect(screen.getByTestId("donations-total")).toHaveTextContent("$19.75");
    const rows = screen.getAllByTestId("donation-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Solana Pay")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link", { name: "View receipt" })).toHaveAttribute("href", "/receipt/ctb_aaaaaaaaaaaaaaaa");
    expect(within(rows[1]).getByText("Round contribution")).toBeInTheDocument();
    expect(screen.getByTestId("region-totals")).toHaveTextContent("Gulf of Mexico$12.5");
    const regionTable = screen.getByTestId("ngo-regions");
    expect(regionTable).toHaveTextContent("8.4");
    expect(regionTable).toHaveTextContent("$9.0M");
    expect(within(regionTable).getAllByText("No data").length).toBeGreaterThanOrEqual(3); // missing score, gap, date
    expect(screen.getByTestId("ngo-alerts")).toHaveTextContent("Great Barrier Reef: Critical");
    expect(screen.getByText(/grants@example.org/)).toBeInTheDocument();
    expect(screen.getByLabelText("Website")).toHaveValue("https://www.worldwildlife.org");
  });

  it("saves profile edits with PATCH", async () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: ngoPrivate.id });
    const patches = [];
    const fetchMock = renderPage({
      "/api/v1/regions": regions,
      "/api/v1/ngos/me/dashboard": dashboard,
      "/api/v1/ngos/me": (_url, init) => {
        patches.push({ method: init.method, body: JSON.parse(init.body) });
        return { ...ngoPrivate, description: "Updated." };
      },
    });
    const user = userEvent.setup();
    const description = await screen.findByLabelText("Description");
    await user.clear(description);
    await user.type(description, "Updated.");
    await user.click(screen.getByRole("checkbox", { name: "Baltic Sea" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(patches).toEqual([
      { method: "PATCH", body: { description: "Updated.", website: "https://www.worldwildlife.org", regions: ["great_barrier_reef", "gulf_of_mexico", "baltic_sea"] } },
    ]);
    await waitFor(() => expect(fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/me/dashboard")).length).toBe(2));
  });

  it("shows a pending application's state and an empty donation list", async () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: ngoPrivate.id });
    const pending = { ...ngoPrivate, status: "pending", verified_at: null };
    renderPage({
      "/api/v1/regions": regions,
      "/api/v1/ngos/me/dashboard": { ...dashboard, ngo: pending, donations: [], totals: { total_usd: 0, count: 0, by_region: [] }, alerts: [], payout_wallet_active: false },
    });
    expect(await screen.findByTestId("ngo-status")).toHaveTextContent("An admin will review your application");
    expect(screen.getByTestId("no-donations")).toBeInTheDocument();
    expect(screen.getByText("No active alerts in your regions.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Public profile" })).not.toBeInTheDocument();
  });

  it("drops an expired session and asks to sign in again", async () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: ngoPrivate.id });
    renderPage({ "/api/v1/regions": regions }, { status: { "/api/v1/ngos/me/dashboard": 401 } });
    expect(await screen.findByText("Your session ended. Sign in again.")).toBeInTheDocument();
    expect(window.sessionStorage.getItem(NGO_SESSION_KEY)).toBeNull();
  });

  it("sign out clears the session", async () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: ngoPrivate.id });
    renderPage({ "/api/v1/regions": regions, "/api/v1/ngos/me/dashboard": dashboard });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Sign out/ }));
    expect(window.sessionStorage.getItem(NGO_SESSION_KEY)).toBeNull();
    expect(screen.getByTestId("ngo-signin")).toBeInTheDocument();
  });
});
