import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DonateModal, { readContribution } from "./DonateModal";
import { SIG } from "../../test/fixtures";

function stubContribute(responseBody) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(responseBody), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("DonateModal (no Stripe key: demo pledge)", () => {
  it("renders nothing without a round id", () => {
    const { container } = render(<DonateModal open roundId={undefined} onClose={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows a labelled demo pledge with no card field and posts the pledge", async () => {
    const fetchMock = stubContribute({
      status: "demo_pledge",
      round_id: "round_gbr_1",
      amount_usd: 100,
      solana_tx_hash: SIG,
      blockchain_status: "confirmed",
    });
    const user = userEvent.setup();
    render(<DonateModal open roundId="round_gbr_1" regionName="Great Barrier Reef" onClose={() => {}} />);

    expect(screen.getByText(/Demo pledge \(no money moves\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Card \(Stripe test mode\)/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Support Great Barrier Reef/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "$100" }));
    await user.type(screen.getByLabelText(/Email/), "donor@example.com");
    await user.click(screen.getByRole("button", { name: /Record \$100 demo pledge/ }));

    expect(await screen.findByText("Demo pledge recorded")).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/funding/rounds/round_gbr_1/contribute");
    expect(JSON.parse(init.body)).toEqual({ amount_usd: 100, donor_email: "donor@example.com" });

    const link = screen.getByRole("link", { name: /View on Solana Explorer/ });
    expect(link).toHaveAttribute("href", `https://explorer.solana.com/tx/${SIG}?cluster=devnet`);
    // No contribution id in this (older) response shape: no receipt link.
    expect(screen.queryByRole("link", { name: "View receipt" })).not.toBeInTheDocument();
  });

  it("links to the receipt after a demo pledge", async () => {
    stubContribute({ status: "demo_pledge", contribution_id: "ctb_00aa11bb22cc33dd", blockchain_hash: "mock_1", on_chain: false });
    const user = userEvent.setup();
    render(<DonateModal open roundId="r1" onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /demo pledge/ }));
    expect(await screen.findByRole("link", { name: "View receipt" })).toHaveAttribute("href", "/receipt/ctb_00aa11bb22cc33dd");
  });

  it("offers no receipt for an unpaid PaymentIntent", async () => {
    stubContribute({ status: "requires_payment", contribution_id: "ctb_00aa11bb22cc33dd", client_secret: "pi_1_secret_2", stripe_payment_intent: "pi_1" });
    const user = userEvent.setup();
    render(<DonateModal open roundId="r1" onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /demo pledge/ }));
    expect(await screen.findByText("Demo pledge recorded")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View receipt" })).not.toBeInTheDocument();
  });

  it("shows a local ledger id, not an explorer link, when the record is not on-chain", async () => {
    stubContribute({ status: "demo_pledge", blockchain_hash: "local-123", blockchain_status: "mock" });
    const user = userEvent.setup();
    render(<DonateModal open roundId="r1" onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /demo pledge/ }));
    expect(await screen.findByText("local-123")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Solana Explorer/ })).not.toBeInTheDocument();
  });

  it("shows the API error and lets the user retry", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: "Funding round not found" }), { status: 404 }))
    );
    const user = userEvent.setup();
    render(<DonateModal open roundId="missing" onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /demo pledge/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Funding round not found");
    expect(screen.getByRole("button", { name: /demo pledge/ })).toBeEnabled();
  });

  it("closes on Escape", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<DonateModal open roundId="r1" onClose={onClose} />);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("readContribution", () => {
  it("reads both the old and the new response shapes", () => {
    expect(readContribution({ client_secret: "pi_1_secret_2", tx_hash: SIG })).toMatchObject({
      clientSecret: "pi_1_secret_2",
      txHash: SIG,
      isDemo: false,
    });
    expect(readContribution({ status: "demo_pledge", blockchain_hash: "h" })).toMatchObject({ isDemo: true, txHash: "h" });
  });
});
