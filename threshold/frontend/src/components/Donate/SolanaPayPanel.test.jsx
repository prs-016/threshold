import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DonateModal from "./DonateModal";
import { POLL_MS, isSolanaPayUrl } from "./SolanaPayPanel";
import { SIG } from "../../test/fixtures";

const RECIPIENT = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin";
const REFERENCE = "7v54NWdBtkjuAFJrLGsS2SXnuk8nKam81mZJeeYxVFi9";
const MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
const URL_ = `solana:${RECIPIENT}?amount=50&spl-token=${MINT}&reference=${REFERENCE}&label=THRESHOLD&message=Donation%20to%20Reef&memo=threshold%3Actb_0123456789abcdef`;

// Shape of POST /api/v1/funding/rounds/{id}/solana-pay (backend/models/solana_pay.py).
const CREATED = {
  reference: REFERENCE,
  url: URL_,
  round_id: "round_gbr_1",
  contribution_id: "ctb_0123456789abcdef",
  amount_usd: 50,
  amount: "50",
  recipient: RECIPIENT,
  spl_token: MINT,
  label: "THRESHOLD",
  message: "Donation to Reef",
  memo: "threshold:ctb_0123456789abcdef",
  status: "pending",
  network: "devnet",
  created_at: "2026-12-30T10:00:00+00:00",
  expires_at: "2026-12-30T10:30:00+00:00",
};

const statusBody = (overrides = {}) => ({
  reference: REFERENCE,
  round_id: "round_gbr_1",
  contribution_id: "ctb_0123456789abcdef",
  status: "pending",
  amount_usd: 50,
  recipient: RECIPIENT,
  spl_token: MINT,
  expires_at: CREATED.expires_at,
  paid_at: null,
  signature: null,
  payer: null,
  explorer_url: null,
  record_tx_hash: null,
  record_type: null,
  record_explorer_url: null,
  raised_amount: 1000,
  check_error: null,
  ...overrides,
});

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });

function stubApi(statuses, { create = () => json(CREATED) } = {}) {
  const queue = [...statuses];
  const fetchMock = vi.fn(async (url) => {
    if (String(url).endsWith("/solana-pay")) return create();
    if (String(url).includes("/funding/solana-pay/")) return json(queue.length > 1 ? queue.shift() : queue[0]);
    throw new Error(`unexpected fetch ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const statusCalls = (fetchMock) => fetchMock.mock.calls.filter(([url]) => String(url).includes("/funding/solana-pay/"));

async function openSolana(user, props = {}) {
  const view = render(<DonateModal open roundId="round_gbr_1" regionName="Great Barrier Reef" onClose={() => {}} {...props} />);
  await user.click(screen.getByRole("button", { name: "Pay with Solana (devnet USDC)" }));
  return view;
}

describe("Solana Pay in the donate modal", () => {
  let user;
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("creates a request, shows the QR code and wallet link, polls, then shows the confirmed signature", async () => {
    const fetchMock = stubApi([
      statusBody(),
      statusBody({
        status: "paid",
        signature: SIG,
        payer: RECIPIENT,
        explorer_url: `https://explorer.solana.com/tx/${SIG}?cluster=devnet`,
        record_type: "memo",
        record_tx_hash: SIG,
        record_explorer_url: `https://explorer.solana.com/tx/${SIG}?cluster=devnet`,
      }),
    ]);
    await openSolana(user);
    expect(screen.getByText("Devnet test tokens only.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Create 50 devnet USDC request/ }));

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/funding/rounds/round_gbr_1/solana-pay");
    expect(JSON.parse(init.body)).toEqual({ amount_usd: 50 });

    const qr = await screen.findByTestId("solana-pay-qr");
    expect(Number(qr.getAttribute("data-qr-version"))).toBeGreaterThanOrEqual(10);
    expect(qr.querySelector("path").getAttribute("d")).toMatch(/^M4,4h1v1h-1z/);
    expect(screen.getByRole("link", { name: /Open in wallet/ })).toHaveAttribute("href", URL_);
    expect(screen.getByTestId("solana-pay-amount")).toHaveTextContent("50 USDC (devnet)");
    expect(screen.getByText("Devnet test tokens only.")).toBeInTheDocument();
    expect(statusCalls(fetchMock)).toHaveLength(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS);
    });
    expect(statusCalls(fetchMock)).toHaveLength(1);
    expect(statusCalls(fetchMock)[0][0]).toBe(`http://localhost:8000/api/v1/funding/solana-pay/${REFERENCE}`);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS);
    });
    expect(await screen.findByText("Devnet payment confirmed")).toBeInTheDocument();
    expect(screen.getByTestId("solana-pay-signature")).toHaveTextContent(SIG);
    expect(screen.getByRole("link", { name: /View payment on Solana Explorer/ })).toHaveAttribute(
      "href",
      `https://explorer.solana.com/tx/${SIG}?cluster=devnet`
    );
    expect(screen.getByRole("link", { name: /View THRESHOLD record/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View receipt" })).toHaveAttribute("href", "/receipt/ctb_0123456789abcdef");

    // Polling stops once paid.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS * 4);
    });
    expect(statusCalls(fetchMock)).toHaveLength(2);
  });

  it("shows the server's reason when Solana Pay is not configured", async () => {
    stubApi([], {
      create: () => json({ detail: "Solana Pay not configured: set SOLANA_PAY_RECIPIENT (a devnet wallet) or SOLANA_KEYPAIR" }, 409),
    });
    await openSolana(user);
    await user.click(screen.getByRole("button", { name: /devnet USDC request/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Solana Pay not configured");
    expect(screen.queryByTestId("solana-pay-qr")).not.toBeInTheDocument();
  });

  it("stops polling and says so when the request expires", async () => {
    const fetchMock = stubApi([statusBody({ status: "expired" })]);
    await openSolana(user);
    await user.click(screen.getByRole("button", { name: /devnet USDC request/ }));
    await screen.findByTestId("solana-pay-qr");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(/expired/);
    expect(screen.queryByTestId("solana-pay-qr")).not.toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    });
    expect(statusCalls(fetchMock)).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Start a new request/ })).toBeInTheDocument();
  });

  it("shows check errors while it keeps polling, and stops when the modal closes", async () => {
    const fetchMock = stubApi([statusBody({ check_error: "Solana RPC unavailable, try again shortly" })]);
    const view = await openSolana(user);
    await user.click(screen.getByRole("button", { name: /devnet USDC request/ }));
    await screen.findByTestId("solana-pay-qr");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS * 2);
    });
    expect(screen.getByTestId("solana-pay-check-error")).toHaveTextContent("RPC unavailable");
    expect(statusCalls(fetchMock)).toHaveLength(2);
    view.rerender(<DonateModal open={false} roundId="round_gbr_1" onClose={() => {}} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    });
    expect(statusCalls(fetchMock)).toHaveLength(2);
  });

  it("refuses a non-Solana-Pay URL from the server", async () => {
    stubApi([], { create: () => json({ ...CREATED, url: "javascript:alert(1)" }) });
    await openSolana(user);
    await user.click(screen.getByRole("button", { name: /devnet USDC request/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("did not return a Solana Pay URL");
  });
});

describe("isSolanaPayUrl", () => {
  it("accepts solana: transfer URLs only", () => {
    expect(isSolanaPayUrl(URL_)).toBe(true);
    expect(isSolanaPayUrl(`solana:${RECIPIENT}`)).toBe(true);
    expect(isSolanaPayUrl("solana:https://example.com/pay")).toBe(false);
    expect(isSolanaPayUrl("https://example.com")).toBe(false);
    expect(isSolanaPayUrl(null)).toBe(false);
  });
});
