import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import ImpactPage from "./ImpactPage";
import ImpactRoundPage from "./ImpactRoundPage";
import { makeFetch, routes, SIG } from "../test/fixtures";
import { explorerLink, progressPercent, reportLink, shortHash } from "../utils/impact";

const createGlobe = vi.hoisted(() => vi.fn());
vi.mock("globe.gl", () => ({ default: createGlobe }));

const TX = `https://explorer.solana.com/tx/${SIG}?cluster=devnet`;
const PDA = "DC1BrT4hqrE8ySArAqfezgocEojJ36vSzadAV7RNuoKU";

// Shapes follow backend/models/impact.py.
const chainRound = {
  round_id: "round_gbr",
  title: "Great Barrier Reef thermal response",
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  db_status: "active",
  status: "deploying",
  source: "chain",
  note: null,
  raised_usd: 15000,
  target_usd: 20000,
  progress_pct: 75,
  deadline: "2027-03-01T00:00:00+00:00",
  charity_wallets: ["GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB"],
  tranches: [
    { index: 1, percentage: 40, released: true, amount_usd: 6000, tx_hash: SIG, explorer_url: TX, record_type: "program" },
    { index: 2, percentage: 30, released: false, amount_usd: 4500 },
    { index: 3, percentage: 30, released: false, amount_usd: 4500 },
  ],
  progress_reports: {
    count: 1,
    latest_hash: "ab".repeat(32),
    reports: [
      {
        report_number: 1,
        report_hash: "ab".repeat(32),
        report_url: "https://example.org/report-q1.pdf",
        tx_hash: SIG,
        explorer_url: TX,
        record_type: "program",
        on_chain: true,
        origin: "app",
      },
    ],
  },
  impact: { recorded: false, pre_score: null, post_score: null, change: null, verified_on_chain: false },
  chain: {
    program_id: "Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11",
    authority: "9C6hybhQ6Aycep9jaUnP6uL9ZYvDjUp1aSkFWPUFJtpj",
    round_pda: PDA,
    explorer_url: `https://explorer.solana.com/address/${PDA}?cluster=devnet`,
    fetched_at: "2026-12-30T10:00:00+00:00",
    cached: false,
  },
  ledger_count: 1,
  ledger: null,
};

const dbRound = {
  ...chainRound,
  round_id: "round_baltic",
  title: "Baltic hypoxia round",
  region_id: "baltic_sea",
  region_name: "Baltic Sea",
  status: "active",
  source: "database",
  note: "No Solana program is configured (SOLANA_PROGRAM_ID), so this view shows the app's database records.",
  raised_usd: 0,
  target_usd: 5000,
  charity_wallets: [],
  tranches: [1, 2, 3].map((index) => ({ index, percentage: [40, 30, 30][index - 1], released: false, amount_usd: null })),
  progress_reports: { count: 0, latest_hash: null, reports: [] },
  impact: {
    recorded: true,
    pre_score: 20,
    post_score: 35,
    change: 15,
    verified_on_chain: false,
    tx_hash: "mock_abc",
    explorer_url: null,
    record_type: "mock",
  },
  chain: null,
  ledger_count: 0,
};

const list = { network: "solana-devnet", chain_configured: true, program_id: chainRound.chain.program_id, note: null, rounds: [chainRound, dbRound] };

function renderAt(path, table) {
  vi.stubGlobal("fetch", makeFetch(table));
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/impact" element={<ImpactPage />} />
        <Route path="/impact/:roundId" element={<ImpactRoundPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe("ImpactPage", () => {
  it("lists rounds with progress, tranches, reports and impact", async () => {
    renderAt("/impact", { ...routes, "/api/v1/impact/rounds": list });
    const cards = await screen.findAllByTestId("impact-round");
    expect(cards).toHaveLength(2);

    const chain = within(cards[0]);
    expect(chain.getByRole("link", { name: chainRound.title })).toHaveAttribute("href", "/impact/round_gbr");
    expect(chain.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "75");
    expect(chain.getByText("75% raised")).toBeInTheDocument();
    const steps = chain.getAllByTestId("tranche-step");
    expect(steps.map((s) => s.dataset.released)).toEqual(["true", "false", "false"]);
    expect(within(steps[0]).getByRole("link", { name: /View on Solana Explorer/ })).toHaveAttribute("href", TX);
    expect(within(steps[1]).queryByRole("link")).not.toBeInTheDocument();
    const report = chain.getByTestId("report-entry");
    expect(within(report).getByRole("link", { name: "Open report" })).toHaveAttribute("href", "https://example.org/report-q1.pdf");
    expect(within(report).getByText(`Hash ${"ab".repeat(32)}`)).toBeInTheDocument();
    expect(chain.getByTestId("impact-not-reported")).toHaveTextContent("Not reported yet");

    const db = within(cards[1]);
    expect(db.getByText("0% raised")).toBeInTheDocument();
    expect(db.getByTestId("reports-empty")).toBeInTheDocument();
    expect(db.getByTestId("impact-scores")).toHaveTextContent("+15");
    expect(db.getByText(/not on the Solana program/)).toBeInTheDocument();
    expect(db.getByTestId("round-note")).toHaveTextContent("SOLANA_PROGRAM_ID");
  });

  it("shows the verified badge only for rounds read from chain", async () => {
    const unavailable = { ...dbRound, round_id: "round_x", source: "unavailable", note: "Couldn't reach the Solana RPC" };
    renderAt("/impact", { ...routes, "/api/v1/impact/rounds": { ...list, rounds: [chainRound, dbRound, unavailable] } });
    const cards = await screen.findAllByTestId("impact-round");
    expect(within(cards[0]).getByTestId("verified-badge")).toHaveTextContent("Verified on Solana devnet");
    expect(within(cards[1]).queryByTestId("verified-badge")).not.toBeInTheDocument();
    expect(within(cards[1]).getByTestId("source-badge")).toHaveTextContent("App database");
    expect(within(cards[2]).queryByTestId("verified-badge")).not.toBeInTheDocument();
    expect(within(cards[2]).getByTestId("source-badge")).toHaveTextContent("Chain unavailable");
    expect(screen.getAllByTestId("verified-badge")).toHaveLength(1);
  });

  it("shows the empty state and the list-level note", async () => {
    renderAt("/impact", {
      ...routes,
      "/api/v1/impact/rounds": { ...list, chain_configured: false, note: "No Solana program is configured.", rounds: [] },
    });
    expect(await screen.findByTestId("impact-empty")).toHaveTextContent("No funding rounds yet");
    expect(screen.getByTestId("impact-note")).toHaveTextContent("No Solana program is configured.");
  });

  it("shows an error with a working retry", async () => {
    let fail = true;
    const ok = makeFetch({ ...routes, "/api/v1/impact/rounds": list });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input) => {
        if (fail) {
          fail = false;
          return new Response("boom", { status: 500 });
        }
        return ok(input);
      })
    );
    render(
      <MemoryRouter initialEntries={["/impact"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <ImpactPage />
      </MemoryRouter>
    );
    expect(await screen.findByTestId("impact-error")).toHaveTextContent("Couldn't load the impact records");
    await userEvent.setup().click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findAllByTestId("impact-round")).toHaveLength(2);
  });
});

describe("ImpactRoundPage", () => {
  const detail = {
    ...chainRound,
    impact: { recorded: true, pre_score: 40, post_score: 62, change: 22, verified_on_chain: true, tx_hash: SIG, explorer_url: TX, record_type: "program" },
    ledger: [
      {
        tx_hash: SIG,
        kind: "disbursement",
        record_type: "program",
        on_chain: true,
        explorer_url: TX,
        amount_usd: 6000,
        round_id: "round_gbr",
        tranche: 1,
        status: "submitted_on_chain",
        timestamp: "2026-12-02T10:00:00+00:00",
      },
    ],
  };

  it("renders the round with chain details, wallets and ledger", async () => {
    renderAt("/impact/round_gbr", { ...routes, "/api/v1/impact/rounds/round_gbr": detail });
    expect(await screen.findByRole("heading", { name: chainRound.title })).toBeInTheDocument();
    expect(screen.getByTestId("verified-badge")).toBeInTheDocument();
    expect(screen.getByTestId("impact-scores")).toHaveTextContent("40");
    expect(screen.getByTestId("impact-scores")).toHaveTextContent("+22");
    expect(screen.getByText("Recorded by the Solana program.", { exact: false })).toBeInTheDocument();
    expect(screen.getByText(chainRound.charity_wallets[0])).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View account on Solana Explorer/ })).toHaveAttribute("href", chainRound.chain.explorer_url);
    const rows = screen.getAllByTestId("ledger-row");
    expect(rows).toHaveLength(1);
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", TX);
    expect(screen.getByRole("link", { name: /All rounds/ })).toHaveAttribute("href", "/impact");
  });

  it("shows database rounds without a verified badge and with no-data wallets", async () => {
    renderAt("/impact/round_baltic", { ...routes, "/api/v1/impact/rounds/round_baltic": { ...dbRound, ledger: [] } });
    expect(await screen.findByRole("heading", { name: dbRound.title })).toBeInTheDocument();
    expect(screen.queryByTestId("verified-badge")).not.toBeInTheDocument();
    expect(screen.getByText(/No data \(charity wallets/)).toBeInTheDocument();
    expect(screen.getByTestId("ledger-empty")).toBeInTheDocument();
    expect(screen.getByText(/No on-chain account is linked/)).toBeInTheDocument();
  });

  it("shows not found for an unknown round", async () => {
    renderAt("/impact/round_nope", routes);
    expect(await screen.findByTestId("impact-not-found")).toBeInTheDocument();
  });
});

describe("impact routing", () => {
  it("is routed lazily and linked in the nav", async () => {
    const { AppRoutes } = await import("../App");
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/impact/rounds": list }));
    render(
      <MemoryRouter initialEntries={["/impact"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <AppRoutes />
      </MemoryRouter>
    );
    expect(await screen.findByRole("heading", { name: "Impact", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Impact$/ })).toHaveAttribute("href", "/impact");
    expect(await screen.findAllByTestId("impact-round")).toHaveLength(2);
  });
});

describe("impact helpers", () => {
  it("computes a clamped progress percent and never invents one", () => {
    expect(progressPercent(50, 200)).toBe(25);
    expect(progressPercent(500, 200)).toBe(100);
    expect(progressPercent(10, 0)).toBeNull();
    expect(progressPercent(null, 100)).toBeNull();
  });

  it("only links to explorer.solana.com and http(s) report URLs", () => {
    expect(explorerLink(TX)).toBe(TX);
    expect(explorerLink("https://evil.example/tx/abc")).toBeNull();
    expect(reportLink({ report_url: "javascript:alert(1)" })).toBeNull();
    expect(reportLink({ report_url: "https://example.org/r.pdf" })).toBe("https://example.org/r.pdf");
    expect(reportLink({})).toBeNull();
    expect(shortHash("a".repeat(64))).toBe(`${"a".repeat(8)}…${"a".repeat(8)}`);
    expect(shortHash(null)).toBe("—");
  });
});
