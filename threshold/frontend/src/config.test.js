import { describe, expect, it, vi } from "vitest";
import { API_URL, apiUrl, isSolanaSignature, resolveApiUrl, resolveStripeKey, solanaExplorerTxUrl } from "./config";
import { SIG } from "./test/fixtures";

describe("resolveApiUrl", () => {
  it("uses VITE_API_URL and trims trailing slashes", () => {
    expect(resolveApiUrl({ VITE_API_URL: " https://api.example.com/// " })).toBe("https://api.example.com");
  });

  it("falls back to localhost in dev", () => {
    const warn = vi.fn();
    expect(resolveApiUrl({ DEV: true }, warn)).toBe("http://localhost:8000");
    expect(warn).not.toHaveBeenCalled();
  });

  it("warns and uses same-origin in a production build with no value", () => {
    const warn = vi.fn();
    expect(resolveApiUrl({ PROD: true, VITE_API_URL: "" }, warn)).toBe("");
    expect(warn).toHaveBeenCalledOnce();
  });

  it("module-level API_URL is the dev fallback under tests", () => {
    expect(API_URL).toBe("http://localhost:8000");
    expect(apiUrl("/api/v1/regions")).toBe("http://localhost:8000/api/v1/regions");
  });
});

describe("resolveStripeKey", () => {
  it("accepts real-looking publishable keys only", () => {
    expect(resolveStripeKey({ VITE_STRIPE_PUBLISHABLE_KEY: "pk_test_51Abc" })).toBe("pk_test_51Abc");
    expect(resolveStripeKey({ VITE_STRIPE_PUBLISHABLE_KEY: "pk_test_placeholder" })).toBe("");
    expect(resolveStripeKey({ VITE_STRIPE_PUBLISHABLE_KEY: "pk_live_51Abc" })).toBe("");
    expect(resolveStripeKey({ VITE_STRIPE_PUBLISHABLE_KEY: "sk_test_secret" })).toBe("");
    expect(resolveStripeKey({})).toBe("");
  });
});

describe("solana helpers", () => {
  it("recognises base58 signatures and builds devnet explorer links", () => {
    expect(isSolanaSignature(SIG)).toBe(true);
    expect(isSolanaSignature("local-abc123")).toBe(false);
    expect(solanaExplorerTxUrl(SIG)).toBe(`https://explorer.solana.com/tx/${SIG}?cluster=devnet`);
  });
});
