import { describe, expect, it } from "vitest";

import {
  buildBadgeSnippet,
  isReceiptId,
  receiptBadgeUrl,
  receiptMoney,
  receiptPageUrl,
  receiptPath,
  shareLinks,
  shareText,
  verificationState,
} from "./receipt";

const receipt = {
  receipt_id: "ctb_0123456789abcdef",
  region_name: "Great Barrier Reef",
  round_title: "Reef heat response",
  amount_usd: 12.5,
  on_chain: true,
  verification: { verified: true, reason: "matches", network: "Solana devnet", cached: false },
};

describe("receipt utils", () => {
  it("accepts only ids the backend accepts", () => {
    expect(isReceiptId("ctb_0123456789abcdef")).toBe(true);
    expect(isReceiptId("5VERv8NMvzbJMEkV8xnrLkEaWRtSz9CosKDYjCJjBRnb")).toBe(true);
    for (const bad of ["", "a/b", "a.b", "<x>", "x".repeat(129), null, 7]) expect(isReceiptId(bad)).toBe(false);
    expect(receiptPath("a/b")).toBeNull();
    expect(receiptPath("ctb_1")).toBe("/receipt/ctb_1");
  });

  it("builds page and badge URLs, absolute even for a same-origin API", () => {
    expect(receiptPageUrl("ctb_1", { origin: "https://threshold.example/" })).toBe("https://threshold.example/receipt/ctb_1");
    expect(receiptBadgeUrl("ctb_1", { apiUrl: "https://api.example/" })).toBe("https://api.example/api/v1/receipts/ctb_1/badge.svg");
    expect(receiptBadgeUrl("ctb_1", { apiUrl: "", origin: "https://app.example" })).toBe(
      "https://app.example/api/v1/receipts/ctb_1/badge.svg"
    );
  });

  it("formats exact amounts", () => {
    expect(receiptMoney(50)).toBe("$50");
    expect(receiptMoney(12.5)).toBe("$12.50");
    expect(receiptMoney(1234.5)).toBe("$1,234.50");
    expect(receiptMoney(null)).toBeNull();
  });

  it("describes verification in plain words", () => {
    expect(verificationState(receipt)).toEqual({ key: "verified", label: "Verified on Solana devnet" });
    expect(verificationState({ ...receipt, verification: { verified: false } }).key).toBe("failed");
    expect(verificationState({ on_chain: false, verification: { verified: null } }).label).toBe("Recorded (not on chain)");
  });

  it("share links are intent URLs with the receipt URL, nothing more", () => {
    const url = "https://threshold.example/receipt/ctb_0123456789abcdef";
    expect(shareText(receipt)).toBe("I donated $12.50 to Great Barrier Reef through THRESHOLD, verified on Solana devnet.");
    const links = shareLinks(receipt, url);
    const x = new URL(links.x);
    expect(x.origin + x.pathname).toBe("https://x.com/intent/post");
    expect(x.searchParams.get("url")).toBe(url);
    expect(x.searchParams.get("text")).toBe(shareText(receipt));
    const li = new URL(links.linkedin);
    expect(li.origin + li.pathname).toBe("https://www.linkedin.com/sharing/share-offsite/");
    expect(li.searchParams.get("url")).toBe(url);
    expect(shareText({ ...receipt, verification: { verified: null } })).not.toMatch(/verified/);
  });

  it("escapes the badge snippet", () => {
    const snippet = buildBadgeSnippet({
      id: "ctb_1",
      receipt: { region_name: '"><script>x</script>' },
      origin: "https://app.example",
      apiUrl: "https://api.example",
    });
    expect(snippet).toContain('href="https://app.example/receipt/ctb_1"');
    expect(snippet).toContain('src="https://api.example/api/v1/receipts/ctb_1/badge.svg"');
    expect(snippet).not.toContain("<script>");
    expect(snippet).toContain("&quot;&gt;&lt;script&gt;");
    expect(buildBadgeSnippet({ id: "bad/id" })).toBe("");
  });
});
