import { verify, createPublicKey } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import VotePage, { NO_WALLET_MESSAGE } from "./VotePage";
import { makeFetch } from "../test/fixtures";
import { ed25519FromSeed } from "../test/ed25519";
import { base58Encode } from "../utils/solanaWallet";

const WEIGHT_RULE = "Weight = total USD of the wallet's paid Solana Pay donations.";

const option = (id, label, extra = {}) => ({
  id,
  label,
  weighted_total: 0,
  weighted_votes: 0,
  zero_weight_votes: 0,
  share: null,
  ...extra,
});

const openProposal = {
  id: "prop_open",
  question: "Which region should the next matching round go to?",
  description: "Pick one.",
  opens_at: "2026-12-29T00:00:00.000Z",
  closes_at: "2027-01-05T00:00:00.000Z",
  created_at: "2026-12-29T00:00:00.000Z",
  status: "open",
  options: [
    option("opt_ct", "Coral Triangle", { weighted_total: 30, weighted_votes: 1, share: 0.75 }),
    option("opt_bs", "Baltic Sea", { weighted_total: 10, weighted_votes: 1, zero_weight_votes: 2, share: 0.25 }),
  ],
  total_weight: 40,
  total_votes: 4,
  zero_weight_votes: 2,
  require_donation: false,
  weight_rule: WEIGHT_RULE,
};

const closedProposal = {
  ...openProposal,
  id: "prop_closed",
  question: "Fund seagrass or mangroves first?",
  description: null,
  status: "closed",
  options: [option("opt_x", "Seagrass"), option("opt_y", "Mangroves")],
  total_weight: 0,
  total_votes: 0,
  zero_weight_votes: 0,
};

function renderPage(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <VotePage />
    </MemoryRouter>
  );
  return fetchMock;
}

function mockWallet(seed = 9) {
  const key = ed25519FromSeed(seed);
  const pubkey = base58Encode(key.publicKey);
  const provider = {
    isPhantom: true,
    connect: vi.fn(async () => ({ publicKey: { toString: () => pubkey } })),
    signMessage: vi.fn(async (bytes, encoding) => ({ signature: key.sign(bytes), publicKey: pubkey, encoding })),
    signTransaction: vi.fn(),
    signAndSendTransaction: vi.fn(),
  };
  vi.stubGlobal("solana", provider);
  return { key, pubkey, provider };
}

describe("VotePage", () => {
  it("says how to get a wallet when none is injected, and still shows results", async () => {
    renderPage({ "/api/v1/proposals": [openProposal, closedProposal] });
    expect(await screen.findByText(openProposal.question)).toBeInTheDocument();
    expect(screen.getByTestId("no-wallet")).toHaveTextContent(NO_WALLET_MESSAGE);
    expect(screen.queryByRole("button", { name: /Connect wallet/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("weight-rule")).toHaveTextContent(WEIGHT_RULE);

    const [openCard, closedCard] = screen.getAllByTestId("proposal-card");
    const totals = within(openCard).getAllByTestId("option-total").map((n) => n.textContent);
    expect(totals).toEqual(["75% · $30", "25% · $10"]);
    expect(within(openCard).getByText(/2 with no verified donation/)).toBeInTheDocument();
    expect(within(openCard).getByTestId("proposal-totals")).toHaveTextContent("$40 of verified donations voted · 4 votes");
    expect(within(closedCard).getByTestId("proposal-status")).toHaveTextContent("closed");
    expect(within(closedCard).getByTestId("proposal-totals")).toHaveTextContent("No weighted votes yet");
    expect(within(closedCard).queryAllByRole("radio")).toHaveLength(0);
  });

  it("shows an empty state with no proposals", async () => {
    renderPage({ "/api/v1/proposals": [] });
    expect(await screen.findByTestId("vote-empty")).toBeInTheDocument();
  });

  it("connects, signs the canonical message with signMessage only, and posts the vote", async () => {
    const { key, pubkey, provider } = mockWallet();
    const posted = [];
    const fetchMock = renderPage({
      "/api/v1/proposals": [openProposal, closedProposal],
      "/api/v1/votes/nonce": { nonce: "nonce-123", issued: "2026-12-30T10:00:00.000Z", expires_at: "x", message_format: "" },
      "/api/v1/proposals/prop_open/vote": (_url, init) => {
        const body = JSON.parse(init.body);
        posted.push(body);
        return { proposal_id: "prop_open", wallet: body.wallet, option_id: body.option_id, weight: 25, replaced: false, message: "Vote recorded" };
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Connect wallet" }));
    expect(await screen.findByTestId("wallet-connected")).toHaveTextContent(pubkey.slice(0, 4));

    const [openCard, closedCard] = screen.getAllByTestId("proposal-card");
    expect(within(closedCard).queryAllByRole("radio")).toHaveLength(0);
    const sign = within(openCard).getByRole("button", { name: /Sign and vote/ });
    expect(sign).toBeDisabled();
    await user.click(within(openCard).getByLabelText("Baltic Sea"));
    await user.click(sign);

    expect(await within(openCard).findByTestId("vote-accepted")).toHaveTextContent("Vote recorded");
    expect(posted).toHaveLength(1);
    const body = posted[0];
    const message = "THRESHOLD vote\nproposal:prop_open\noption:opt_bs\nnonce:nonce-123\nissued:2026-12-30T10:00:00.000Z";
    expect(body).toMatchObject({ wallet: pubkey, option_id: "opt_bs", nonce: "nonce-123", issued: "2026-12-30T10:00:00.000Z" });
    expect(provider.signMessage).toHaveBeenCalledTimes(1);
    expect(new TextDecoder().decode(provider.signMessage.mock.calls[0][0])).toBe(message);
    expect(provider.signMessage.mock.calls[0][1]).toBe("utf8");
    expect(body.signature).toBe(base58Encode(key.sign(new TextEncoder().encode(message))));
    // The posted signature verifies against the wallet key over exactly that text.
    const spki = createPublicKey({
      key: Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), Buffer.from(key.publicKey)]),
      format: "der",
      type: "spki",
    });
    const raw = provider.signMessage.mock.results[0].value;
    expect(verify(null, Buffer.from(message), spki, Buffer.from((await raw).signature))).toBe(true);
    expect(provider.signTransaction).not.toHaveBeenCalled();
    expect(provider.signAndSendTransaction).not.toHaveBeenCalled();
    // Results reload after the vote.
    await waitFor(() =>
      expect(fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/api/v1/proposals")).length).toBeGreaterThanOrEqual(2)
    );
  });

  it("shows the server's reason when a vote is refused, and when the user rejects signing", async () => {
    const { provider } = mockWallet(4);
    const table = {
      "/api/v1/proposals": [openProposal],
      "/api/v1/votes/nonce": { nonce: "nonce-1", issued: "2026-12-30T10:00:00.000Z", expires_at: "x", message_format: "" },
    };
    const fetchMock = makeFetch(table);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input, init) => {
        if (String(input).endsWith("/vote")) {
          return new Response(JSON.stringify({ detail: "nonce already used; request a new one" }), {
            status: 409,
            headers: { "Content-Type": "application/json" },
          });
        }
        return fetchMock(input, init);
      })
    );
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <VotePage />
      </MemoryRouter>
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Connect wallet" }));
    await user.click(await screen.findByLabelText("Coral Triangle"));
    await user.click(screen.getByRole("button", { name: /Sign and vote/ }));
    expect(await screen.findByTestId("vote-error")).toHaveTextContent("nonce already used");

    provider.signMessage.mockRejectedValueOnce(new Error("User rejected the request."));
    await user.click(screen.getByRole("button", { name: /Sign and vote/ }));
    expect(await screen.findByTestId("vote-error")).toHaveTextContent("User rejected the request.");
  });

  it("lists every vote with wallet and weight, and no email", async () => {
    renderPage({
      "/api/v1/proposals": [openProposal],
      "/api/v1/proposals/prop_open/results": {
        ...openProposal,
        votes: [
          { wallet: "GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB", option_id: "opt_ct", weight: 30, signature: "s", message: "m", voted_at: "2026-12-30T10:00:00.000Z" },
          { wallet: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", option_id: "opt_bs", weight: 0, signature: "s", message: "m", voted_at: "2026-12-30T11:00:00.000Z" },
        ],
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Show every vote/ }));
    const rows = await screen.findAllByTestId("vote-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("GmaD…AEGB");
    expect(rows[0]).toHaveTextContent("Coral Triangle");
    expect(rows[0]).toHaveTextContent("$30");
    expect(rows[1]).toHaveTextContent("0 (no donation)");
  });

  it("shows an error with retry when proposals fail to load", async () => {
    renderPage({});
    expect(await screen.findByTestId("vote-load-error")).toBeInTheDocument();
  });
});
