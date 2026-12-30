import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import LedgerPage from "./LedgerPage";
import { makeFetch, routes, SIG } from "../test/fixtures";
import { isExplorerUrl, ledgerExplorerUrl, normalizeLedgerRow, transactionToLedgerRow } from "../utils/ledger";

const EXPLORER = `https://explorer.solana.com/tx/${SIG}?cluster=devnet`;

const ledger = [
  {
    tx_hash: SIG,
    record_type: "program",
    on_chain: true,
    explorer_url: EXPLORER,
    amount_usdc: 50,
    round_id: "round_gbr_1",
    kind: "contribution",
    timestamp: "2026-12-01T10:00:00Z",
  },
  {
    tx_hash: "4sGjMW1sUnHzSxGspuhpqLDx6wiyjNtZAMdL4VZHirAn6Jm9a8eK3tEpfgUuD8nT9UKNRj8Dp1PbYvS2PHfmP5mZ",
    record_type: "memo",
    on_chain: true,
    explorer_url: null,
    amount_usd: 2_000,
    round_id: "round_gbr_1",
    kind: "disbursement",
    timestamp: "2026-12-02T10:00:00Z",
  },
  {
    tx_hash: "local-abc123",
    record_type: "mock",
    on_chain: false,
    explorer_url: "https://explorer.solana.com/tx/local-abc123",
    amount_usdc: 25,
    round_id: "round_gbr_1",
    kind: "contribution",
    timestamp: "2026-12-03T10:00:00Z",
  },
];

function renderLedger(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <LedgerPage />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("LedgerPage", () => {
  it("renders one row per ledger record with kind, amount and record-type badge", async () => {
    renderLedger({ ...routes, "/api/v1/fund/ledger": ledger });
    const rows = await screen.findAllByTestId("ledger-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("contribution")).toBeInTheDocument();
    expect(within(rows[0]).getByTestId("record-type-badge")).toHaveTextContent("Solana program");
    expect(within(rows[0]).getByText(/\$50/)).toBeInTheDocument();
    expect(within(rows[1]).getByText("disbursement")).toBeInTheDocument();
    expect(within(rows[1]).getByTestId("record-type-badge")).toHaveTextContent("Solana memo");
    expect(within(rows[1]).getByText(/\$2k/)).toBeInTheDocument();
    expect(within(rows[2]).getByTestId("record-type-badge")).toHaveTextContent("Local demo");
    expect(screen.getByText(/written to Solana devnet/)).toBeInTheDocument();
  });

  it("links to Solana Explorer only for on-chain rows that have an explorer_url", async () => {
    renderLedger({ ...routes, "/api/v1/fund/ledger": ledger });
    const rows = await screen.findAllByTestId("ledger-row");
    const link = within(rows[0]).getByRole("link", { name: /View on Solana Explorer/ });
    expect(link).toHaveAttribute("href", EXPLORER);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    // on-chain but no URL: no link
    expect(within(rows[1]).queryByRole("link")).not.toBeInTheDocument();
    // URL present but not on-chain: no link
    expect(within(rows[2]).queryByRole("link")).not.toBeInTheDocument();
  });

  it("shows an empty state when the ledger has no records", async () => {
    renderLedger({ ...routes, "/api/v1/fund/ledger": [] });
    expect(await screen.findByTestId("ledger-empty")).toHaveTextContent("No ledger records yet");
    expect(screen.queryByTestId("ledger-row")).not.toBeInTheDocument();
  });

  it("shows an error state with a retry when the API fails", async () => {
    let calls = 0;
    const table = {
      ...routes,
      "/api/v1/fund/ledger": () => {
        calls += 1;
        return ledger;
      },
    };
    const failing = vi.fn(async (input) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/v1/fund/ledger" && calls === 0) {
        calls += 1;
        return new Response("boom", { status: 500 });
      }
      return makeFetch(table)(input);
    });
    vi.stubGlobal("fetch", failing);
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <LedgerPage />
      </MemoryRouter>
    );
    expect(await screen.findByTestId("ledger-error")).toHaveTextContent("Couldn't load the ledger");
    await userEvent.setup().click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findAllByTestId("ledger-row")).toHaveLength(3);
  });

  it("falls back to /fund/transactions when the ledger endpoint is missing (404)", async () => {
    // routes has no /api/v1/fund/ledger, so makeFetch answers 404
    renderLedger(routes);
    const rows = await screen.findAllByTestId("ledger-row");
    expect(rows).toHaveLength(2);
    expect(screen.getByTestId("ledger-fallback-note")).toBeInTheDocument();
    expect(within(rows[0]).getByTestId("record-type-badge")).toHaveTextContent("Solana devnet");
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", EXPLORER);
    expect(within(rows[1]).getByTestId("record-type-badge")).toHaveTextContent("Local demo");
    expect(within(rows[1]).queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("ledger helpers", () => {
  it("only trusts https explorer.solana.com URLs", () => {
    expect(isExplorerUrl(EXPLORER)).toBe(true);
    expect(isExplorerUrl("http://explorer.solana.com/tx/abc")).toBe(false);
    expect(isExplorerUrl("https://explorer.solana.com.evil.example/tx/abc")).toBe(false);
    expect(isExplorerUrl("javascript:alert(1)")).toBe(false);
    expect(isExplorerUrl(null)).toBe(false);
    expect(ledgerExplorerUrl({ on_chain: true, explorer_url: "https://evil.example/tx" })).toBeNull();
    expect(ledgerExplorerUrl({ on_chain: "true", explorer_url: EXPLORER })).toBeNull();
  });

  it("normalizes amounts and kinds", () => {
    expect(normalizeLedgerRow({ amount_usd: 10 })).toMatchObject({ amount: 10, currency: "USD", kind: "contribution" });
    expect(normalizeLedgerRow({ amount_usdc: 5, tranche: 2 })).toMatchObject({ amount: 5, currency: "USDC", kind: "disbursement" });
    expect(transactionToLedgerRow({ tx_hash: SIG, status: "failed", tranche: 0 })).toMatchObject({ on_chain: false, record_type: "mock" });
  });
});
