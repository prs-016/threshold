import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import { SIG, makeFetch, routes } from "../test/fixtures";
import { activePool } from "../test/matchingFixtures";

const { TopLevelRoutes } = await import("../App");

const PAY = "4uQeVj5tqViQh7yWWGStvkEG1Zmhx6uasJtWCJziofM3J6cN1ZPkLPpoHDrUNqS4vQWiY1k1ESvdCBJtX3EnJNa2";

const settledPool = {
  ...activePool,
  id: "pool_settled",
  sponsor_name: "Blue Sponsor",
  scope: "region",
  round_id: null,
  round_title: null,
  phase: "settled",
  status: "settled",
  matched_usd: 40,
  paid_usd: 40,
  pledged_usd: 0,
  remaining_usd: 60,
  cap_usd: 100,
  match_count: 1,
};

const poolDetail = {
  ...settledPool,
  donated_usd: 40,
  ngo_wallet: "Ngo11111111111111111111111111111111111111111",
  note: null,
  closed_at: "2026-12-20T00:00:00+00:00",
  rule: "Matches apply to Solana Pay (devnet USDC) donations once they are paid.",
  settlement: {
    tx_signature: SIG,
    explorer_url: `https://explorer.solana.com/tx/${SIG}?cluster=devnet`,
    settled_at: "2026-12-21T00:00:00+00:00",
    settled_usd: 40,
    record_tx_hash: "mock_abc",
    record_on_chain: false,
    record_explorer_url: null,
  },
  matches: [
    {
      pool_id: "pool_settled",
      donation_signature: PAY,
      donation_explorer_url: `https://explorer.solana.com/tx/${PAY}?cluster=devnet`,
      contribution_id: "ctb_0123456789abcdef",
      round_id: "round_gbr_1",
      donation_usd: 40,
      matched_usd: 40,
      matched_at: "2026-12-10T00:00:00+00:00",
      status: "paid",
      paid_at: "2026-12-21T00:00:00+00:00",
      record_tx_hash: "mock_def",
      record_type: "mock",
      on_chain: false,
      record_explorer_url: null,
    },
  ],
};

function renderAt(path, extra = {}) {
  const fetchMock = makeFetch({
    ...routes,
    "/api/v1/matching/pools": [activePool, settledPool],
    "/api/v1/matching/pools/pool_settled": poolDetail,
    ...extra,
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <TopLevelRoutes />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("/matching", () => {
  it("lists live pools, then the rest on request", async () => {
    renderAt("/matching");
    expect(await screen.findByRole("heading", { name: "Sponsors matching donations" })).toBeInTheDocument();
    expect(await screen.findByText(/Reef Sponsor/)).toBeInTheDocument();
    expect(screen.queryByText(/Blue Sponsor/)).not.toBeInTheDocument();
    expect(screen.getByTestId("matching-total-matched")).toHaveTextContent("$290");
    expect(screen.getByTestId("matching-total-paid")).toHaveTextContent("$40");
    await userEvent.setup().click(screen.getByRole("button", { name: "All" }));
    expect(screen.getAllByTestId("pool-progress")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Matching" })).toBeInTheDocument();
  });

  it("says so when there are no pools", async () => {
    renderAt("/matching", { "/api/v1/matching/pools": [] });
    expect(await screen.findByTestId("matching-empty")).toHaveTextContent("No matching pools yet.");
  });

  it("shows an error with retry", async () => {
    const fetchMock = makeFetch(routes);
    vi.stubGlobal("fetch", vi.fn(async (input, init) => {
      if (String(input).includes("/matching/")) return new Response("{}", { status: 500 });
      return fetchMock(input, init);
    }));
    render(
      <MemoryRouter initialEntries={["/matching"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TopLevelRoutes />
      </MemoryRouter>
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load matching pools.");
  });
});

describe("/matching/:poolId", () => {
  it("shows the terms, settlement and every match", async () => {
    renderAt("/matching/pool_settled");
    expect(await screen.findByRole("heading", { name: "Blue Sponsor: 1:1 match up to $100" })).toBeInTheDocument();
    const settlement = screen.getByTestId("pool-settlement");
    expect(within(settlement).getByRole("link")).toHaveAttribute("href", `https://explorer.solana.com/tx/${SIG}?cluster=devnet`);
    expect(settlement).toHaveTextContent("Not on chain");
    const rows = screen.getAllByTestId("pool-match-row");
    expect(rows).toHaveLength(1);
    expect(within(rows[0]).getByRole("link", { name: "View" })).toHaveAttribute("href", "/receipt/ctb_0123456789abcdef");
    expect(rows[0]).toHaveTextContent("Paid");
  });

  it("shows not found", async () => {
    renderAt("/matching/pool_missing");
    expect(await screen.findByTestId("pool-not-found")).toBeInTheDocument();
  });
});

describe("pools on other pages", () => {
  it("the Fund page shows a round's pool and the match in the donate modal", async () => {
    const roundPool = { ...activePool, round_id: "round_gbr_1" };
    renderAt("/fund", { "/api/v1/matching/pools": [roundPool] });
    expect(await screen.findByTestId("pool-progress")).toHaveTextContent("$250 matched of $1,000");
    await userEvent.setup().click(screen.getByRole("button", { name: "Contribute" }));
    expect(await screen.findByTestId("match-quote")).toHaveTextContent("your $50 becomes $100");
  });

  it("the region page shows the region's pools", async () => {
    const fetchMock = renderAt("/region/great_barrier_reef", { "/api/v1/matching/pools": [activePool] });
    expect(await screen.findByText("Sponsor matching")).toBeInTheDocument();
    expect(screen.getByTestId("pool-progress")).toHaveTextContent("Reef Sponsor");
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/matching/pools"));
    expect(String(call[0])).toContain("region_id=great_barrier_reef");
  });

  it("the receipt shows the sponsor match", async () => {
    const receipt = {
      receipt_id: "ctb_0123456789abcdef",
      contribution_id: "ctb_0123456789abcdef",
      round_id: "round_gbr_1",
      round_title: "Reef heat response",
      region_id: "great_barrier_reef",
      region_name: "Great Barrier Reef",
      amount_usd: 10,
      timestamp: "2026-12-29T18:00:00+00:00",
      record_type: "mock",
      on_chain: false,
      tx_hash: "mock_abc",
      explorer_url: null,
      payment_tx: PAY,
      payment_explorer_url: `https://explorer.solana.com/tx/${PAY}?cluster=devnet`,
      verification: { verified: null, reason: "not on chain", network: null, cached: false },
      matches: [
        {
          pool_id: "pool_reef",
          sponsor_name: "Reef Sponsor",
          ratio_label: "1:1",
          matched_usd: 10,
          status: "pledged",
          paid_at: null,
          record_type: "memo",
          on_chain: true,
          record_tx_hash: SIG,
          record_explorer_url: `https://explorer.solana.com/tx/${SIG}?cluster=devnet`,
        },
      ],
    };
    renderAt("/receipt/ctb_0123456789abcdef", { "/api/v1/receipts/ctb_0123456789abcdef": receipt });
    const section = await screen.findByTestId("receipt-matches");
    expect(screen.getByTestId("receipt-match-total")).toHaveTextContent("This $10 donation became $20 with Reef Sponsor's match.");
    expect(within(section).getByText("Pledged: paid when the sponsor settles")).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: /Match record/ })).toHaveAttribute(
      "href",
      `https://explorer.solana.com/tx/${SIG}?cluster=devnet`
    );
  });

  it("a receipt with no match has no match section", async () => {
    renderAt("/receipt/ctb_0123456789abcdef", {
      "/api/v1/receipts/ctb_0123456789abcdef": {
        receipt_id: "ctb_0123456789abcdef", round_id: "r", amount_usd: 5, timestamp: "2026-12-29T18:00:00+00:00",
        record_type: "mock", on_chain: false, tx_hash: "mock_x", verification: { verified: null, reason: "not on chain" },
      },
    });
    expect(await screen.findByTestId("receipt")).toBeInTheDocument();
    expect(screen.queryByTestId("receipt-matches")).not.toBeInTheDocument();
  });
});
