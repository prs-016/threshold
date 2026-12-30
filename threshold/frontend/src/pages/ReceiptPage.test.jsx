import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import { SIG, makeFetch, routes } from "../test/fixtures";

const { TopLevelRoutes } = await import("../App");

const CID = "ctb_0123456789abcdef";
const PAY = "4uQeVj5tqViQh7yWWGStvkEG1Zmhx6uasJtWCJziofM3J6cN1ZPkLPpoHDrUNqS4vQWiY1k1ESvdCBJtX3EnJNa2";

const verified = {
  receipt_id: CID,
  contribution_id: CID,
  round_id: "round_great_barrier_reef",
  round_title: "Reef heat response",
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  amount_usd: 12.5,
  timestamp: "2026-12-29T18:00:00+00:00",
  record_type: "memo",
  on_chain: true,
  tx_hash: SIG,
  explorer_url: `https://explorer.solana.com/tx/${SIG}?cluster=devnet`,
  payment_tx: PAY,
  payment_explorer_url: `https://explorer.solana.com/tx/${PAY}?cluster=devnet`,
  verification: {
    verified: true,
    reason: "the on-chain memo matches this receipt (round, amount and contribution id)",
    network: "Solana devnet",
    cached: false,
  },
};

const mock = {
  ...verified,
  receipt_id: "ctb_ffffffffffffffff",
  contribution_id: "ctb_ffffffffffffffff",
  record_type: "mock",
  on_chain: false,
  tx_hash: "mock_abc",
  explorer_url: null,
  payment_tx: null,
  payment_explorer_url: null,
  verification: { verified: null, reason: "not on chain", network: null, cached: false },
};

function renderAt(path, extra = {}) {
  const fetchMock = makeFetch({
    ...routes,
    [`/api/v1/receipts/${CID}`]: verified,
    "/api/v1/receipts/ctb_ffffffffffffffff": mock,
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

describe("ReceiptPage", () => {
  it("shows a verified receipt with explorer links, share intents and the badge snippet", async () => {
    renderAt(`/receipt/${CID}`);
    expect(await screen.findByRole("heading", { name: "$12.50 to Great Barrier Reef" })).toBeInTheDocument();
    const status = screen.getByTestId("receipt-verification");
    expect(status).toHaveAttribute("data-state", "verified");
    expect(status).toHaveTextContent("Verified on Solana devnet");
    expect(status).toHaveTextContent("memo matches");
    expect(screen.getByTestId("receipt-tx")).toHaveTextContent(SIG);
    expect(screen.getByTestId("receipt-payment-tx")).toHaveTextContent(PAY);
    expect(screen.getByRole("link", { name: /View record on Solana Explorer/ })).toHaveAttribute("href", verified.explorer_url);
    expect(screen.getByRole("link", { name: /View payment on Solana Explorer/ })).toHaveAttribute("href", verified.payment_explorer_url);

    const receiptUrl = `${window.location.origin}/receipt/${CID}`;
    const x = new URL(screen.getByRole("link", { name: "Share on X" }).getAttribute("href"));
    expect(x.hostname).toBe("x.com");
    expect(x.searchParams.get("url")).toBe(receiptUrl);
    const li = new URL(screen.getByRole("link", { name: "Share on LinkedIn" }).getAttribute("href"));
    expect(li.searchParams.get("url")).toBe(receiptUrl);

    const badgeUrl = `http://localhost:8000/api/v1/receipts/${CID}/badge.svg`;
    expect(screen.getByTestId("receipt-badge")).toHaveAttribute("src", badgeUrl);
    expect(screen.getByTestId("receipt-badge-snippet").value).toContain(`src="${badgeUrl}"`);
    expect(screen.getByTestId("receipt-badge-snippet").value).toContain(`href="${receiptUrl}"`);
  });

  it("copies the receipt link", async () => {
    const user = userEvent.setup(); // installs its own clipboard stub, so replace it after
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    renderAt(`/receipt/${CID}`);
    await user.click(await screen.findByRole("button", { name: /Copy link/ }));
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/receipt/${CID}`);
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
  });

  it("labels a local record as not on chain, with no explorer link", async () => {
    renderAt("/receipt/ctb_ffffffffffffffff");
    expect(await screen.findByTestId("receipt-verification")).toHaveAttribute("data-state", "unchecked");
    expect(screen.getByTestId("receipt-verification")).toHaveTextContent("Recorded (not on chain)");
    expect(screen.queryByRole("link", { name: /Solana Explorer/ })).not.toBeInTheDocument();
    expect(screen.getByText(/local ledger only/)).toBeInTheDocument();
  });

  it("says when a receipt is not found, and never calls the API for an invalid id", async () => {
    const fetchMock = renderAt("/receipt/ctb_unknown");
    expect(await screen.findByTestId("receipt-not-found")).toHaveTextContent("No receipt with this id yet.");
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/v1/receipts/ctb_unknown"))).toBe(true);

    const second = renderAt("/receipt/bad.id");
    await screen.findAllByTestId("receipt-not-found");
    expect(second.mock.calls.some(([u]) => String(u).includes("/api/v1/receipts/"))).toBe(false);
  });

  it("shows a failed verification", async () => {
    const failed = { ...verified, verification: { verified: false, reason: "the on-chain memo has a different amount", network: "Solana devnet", cached: true } };
    renderAt(`/receipt/${CID}`, { [`/api/v1/receipts/${CID}`]: failed });
    const status = await screen.findByTestId("receipt-verification");
    expect(status).toHaveAttribute("data-state", "failed");
    expect(status).toHaveTextContent("different amount");
  });
});
