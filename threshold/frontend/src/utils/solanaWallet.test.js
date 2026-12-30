import { describe, expect, it, vi } from "vitest";

import { ed25519FromSeed } from "../test/ed25519";
import { base58Encode, buildVoteMessage, connectWallet, getInjectedProvider, shortKey, signText } from "./solanaWallet";

describe("base58Encode", () => {
  it("matches known vectors", () => {
    expect(base58Encode(new TextEncoder().encode("hello world"))).toBe("StV1DL6CwTryKyV");
    expect(base58Encode(new Uint8Array(32))).toBe("11111111111111111111111111111111");
    expect(base58Encode(new Uint8Array([0, 0, 1]))).toBe("112");
    expect(base58Encode(new Uint8Array([]))).toBe("");
  });
});

describe("buildVoteMessage", () => {
  it("builds the canonical text and refuses line breaks", () => {
    expect(buildVoteMessage({ proposalId: "p", optionId: "o", nonce: "n", issued: "t" })).toBe(
      "THRESHOLD vote\nproposal:p\noption:o\nnonce:n\nissued:t"
    );
    expect(() => buildVoteMessage({ proposalId: "p\nx", optionId: "o", nonce: "n", issued: "t" })).toThrow();
    expect(() => buildVoteMessage({ proposalId: "p", optionId: "", nonce: "n", issued: "t" })).toThrow();
  });

  it("signs to exactly what the backend (solders) produces for the same key and vote", () => {
    // Vector from backend: Keypair.from_seed(bytes([7]*32)).sign_message(build_vote_message(...)).
    const key = ed25519FromSeed(7);
    const message = buildVoteMessage({
      proposalId: "prop_test",
      optionId: "opt_a",
      nonce: "nonce-abc",
      issued: "2026-12-30T10:00:00.000Z",
    });
    expect(base58Encode(key.publicKey)).toBe("GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB");
    expect(base58Encode(key.sign(new TextEncoder().encode(message)))).toBe(
      "5vo53RN9Toe1GJAHKYLXwa83SnTeH32TRDHTYPYQqXYcyVJY48VZxmoKzree2PL3VuesdU3gs3jyC5QZMDvkQ2Lm"
    );
  });
});

describe("injected provider", () => {
  const provider = (extra = {}) => ({ connect: vi.fn(), signMessage: vi.fn(), ...extra });

  it("prefers window.phantom.solana, falls back to window.solana, ignores incomplete objects", () => {
    const phantom = provider();
    const legacy = provider();
    expect(getInjectedProvider({ phantom: { solana: phantom }, solana: legacy })).toBe(phantom);
    expect(getInjectedProvider({ solana: legacy })).toBe(legacy);
    expect(getInjectedProvider({ solana: { connect: () => {} } })).toBeNull();
    expect(getInjectedProvider({})).toBeNull();
  });

  it("connects and signs with signMessage only", async () => {
    const key = ed25519FromSeed(3);
    const p = provider({
      connect: vi.fn(async () => ({ publicKey: { toBase58: () => base58Encode(key.publicKey) } })),
      signMessage: vi.fn(async (bytes) => ({ signature: key.sign(bytes) })),
      signTransaction: vi.fn(),
      signAndSendTransaction: vi.fn(),
    });
    expect(await connectWallet(p)).toBe(base58Encode(key.publicKey));
    const sig = await signText(p, "hi");
    expect(sig).toBe(base58Encode(key.sign(new TextEncoder().encode("hi"))));
    expect(p.signMessage).toHaveBeenCalledWith(new TextEncoder().encode("hi"), "utf8");
    expect(p.signTransaction).not.toHaveBeenCalled();
    expect(p.signAndSendTransaction).not.toHaveBeenCalled();
  });

  it("rejects a wallet answer that is not a 64-byte signature", async () => {
    await expect(signText(provider({ signMessage: async () => ({ signature: new Uint8Array(10) }) }), "x")).rejects.toThrow(
      /no valid signature/
    );
  });

  it("shortens keys", () => {
    expect(shortKey("GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB")).toBe("GmaD…AEGB");
    expect(shortKey(null)).toBe("");
  });
});
