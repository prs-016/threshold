import { createPublicKey, verify } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import NgoRegisterPage from "./NgoRegisterPage";
import { makeFetch, regions } from "../test/fixtures";
import { ed25519FromSeed } from "../test/ed25519";
import { ngoPrivate } from "../test/ngoFixtures";
import { base58Encode } from "../utils/solanaWallet";

const NONCE = { nonce: "nonce-abc-123", issued: "2026-12-30T10:00:00.000Z", expires_at: "x", registration_format: "", signin_format: "" };

function mockWallet(seed = 4) {
  const key = ed25519FromSeed(seed);
  const pubkey = base58Encode(key.publicKey);
  const provider = {
    connect: vi.fn(async () => ({ publicKey: { toString: () => pubkey } })),
    signMessage: vi.fn(async (bytes) => ({ signature: key.sign(bytes) })),
    signTransaction: vi.fn(),
    signAndSendTransaction: vi.fn(),
  };
  vi.stubGlobal("solana", provider);
  return { key, pubkey, provider };
}

function renderPage(table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <NgoRegisterPage />
    </MemoryRouter>
  );
  return fetchMock;
}

async function fillForm(user) {
  await user.type(screen.getByLabelText(/Legal name/), "World Wildlife Fund");
  await user.type(screen.getByLabelText("EIN"), "521693387");
  await user.type(screen.getByLabelText("Website"), "https://www.worldwildlife.org");
  await user.click(await screen.findByRole("checkbox", { name: "Great Barrier Reef" }));
}

describe("NgoRegisterPage", () => {
  it("says how to get a wallet when none is injected", async () => {
    renderPage({ "/api/v1/regions": regions });
    expect(await screen.findByTestId("no-wallet")).toHaveTextContent("Install Phantom");
    expect(screen.getByRole("button", { name: "Sign and apply" })).toBeDisabled();
  });

  it("checks the form before asking the wallet to sign", async () => {
    const { provider } = mockWallet();
    renderPage({ "/api/v1/regions": regions });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Connect wallet" }));
    await user.type(screen.getByLabelText("EIN"), "123");
    await user.click(screen.getByRole("button", { name: "Sign and apply" }));
    expect(screen.getByText("EIN must have 9 digits, like 12-3456789.")).toBeInTheDocument();
    expect(screen.getByText("Pick 1 to 8 regions.")).toBeInTheDocument();
    expect(provider.signMessage).not.toHaveBeenCalled();
  });

  it("signs the registration message with signMessage only and posts the application", async () => {
    const { key, pubkey, provider } = mockWallet();
    const posted = [];
    renderPage({
      "/api/v1/regions": regions,
      "/api/v1/ngos/nonce": NONCE,
      "/api/v1/ngos/register": (_url, init) => {
        posted.push(JSON.parse(init.body));
        return { ngo: { ...ngoPrivate, status: "pending", wallet: pubkey }, message: "Application received. An admin reviews it before the profile is public." };
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Connect wallet" }));
    expect(await screen.findByTestId("wallet-connected")).toHaveTextContent(pubkey.slice(0, 4));
    await fillForm(user);
    expect(screen.getByTestId("message-preview")).toHaveTextContent("ein:52-1693387");
    await user.type(screen.getByLabelText(/Contact email/), "grants@example.org");
    await user.click(screen.getByRole("button", { name: "Sign and apply" }));

    expect(await screen.findByTestId("ngo-registered")).toHaveTextContent("An admin reviews it");
    expect(screen.getByTestId("ngo-registered")).toHaveTextContent("WORLD WILDLIFE FUND INC");
    expect(provider.signTransaction).not.toHaveBeenCalled();
    expect(provider.signAndSendTransaction).not.toHaveBeenCalled();
    const [body] = posted;
    expect(body).toMatchObject({
      legal_name: "World Wildlife Fund",
      ein: "52-1693387",
      website: "https://www.worldwildlife.org",
      regions: ["great_barrier_reef"],
      contact_email: "grants@example.org",
      description: null,
      wallet: pubkey,
      nonce: NONCE.nonce,
      issued: NONCE.issued,
    });
    // The signature is a real ed25519 signature over the canonical message.
    const signed = provider.signMessage.mock.calls[0][0];
    const text = new TextDecoder().decode(signed);
    expect(text).toBe(`THRESHOLD NGO registration\nein:52-1693387\nwallet:${pubkey}\nnonce:${NONCE.nonce}\nissued:${NONCE.issued}`);
    const spki = Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), Buffer.from(key.publicKey)]);
    const sigBytes = await provider.signMessage.mock.results[0].value;
    expect(verify(null, Buffer.from(signed), createPublicKey({ key: spki, format: "der", type: "spki" }), Buffer.from(sigBytes.signature))).toBe(true);
  });

  it("shows the server's reason when the application is refused", async () => {
    mockWallet();
    renderPage({
      "/api/v1/regions": regions,
      "/api/v1/ngos/nonce": NONCE,
    });
    const fetchMock = vi.fn(async (input) => {
      const url = new URL(input, "http://localhost");
      if (url.pathname === "/api/v1/ngos/register") {
        return new Response(JSON.stringify({ detail: "The IRS name for this EIN is 'WORLD WILDLIFE FUND INC'. Enter your legal name as the IRS has it." }), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        });
      }
      return makeFetch({ "/api/v1/regions": regions, "/api/v1/ngos/nonce": NONCE })(input);
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Connect wallet" }));
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Sign and apply" }));
    expect(await screen.findByTestId("ngo-register-error")).toHaveTextContent("Enter your legal name as the IRS has it");
  });
});
