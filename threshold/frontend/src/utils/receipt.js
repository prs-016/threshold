import { API_URL } from "../config";

// Ids the backend accepts: contribution ids (ctb_...), base58 signatures, mock_<hex>.
export const RECEIPT_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;

export function isReceiptId(value) {
  return typeof value === "string" && RECEIPT_ID_RE.test(value);
}

function siteOrigin(origin) {
  if (origin) return String(origin).replace(/\/+$/, "");
  return typeof window !== "undefined" ? window.location.origin : "";
}

/** The app path for a receipt, or null for an id the backend would reject. */
export function receiptPath(id) {
  return isReceiptId(id) ? `/receipt/${encodeURIComponent(id)}` : null;
}

export function receiptPageUrl(id, { origin } = {}) {
  const path = receiptPath(id);
  return path ? `${siteOrigin(origin)}${path}` : null;
}

/** Absolute badge URL (works on another site even when API_URL is same-origin ""). */
export function receiptBadgeUrl(id, { origin, apiUrl = API_URL } = {}) {
  if (!isReceiptId(id)) return null;
  const base = /^https?:\/\//i.test(apiUrl || "") ? apiUrl.replace(/\/+$/, "") : siteOrigin(origin);
  return `${base}/api/v1/receipts/${encodeURIComponent(id)}/badge.svg`;
}

function escapeAttr(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/** "$50" or "$12.50" (exact, unlike formatMoney's compact "$1k"). */
export function receiptMoney(amount) {
  if (amount == null || amount === "") return null;
  const n = Number(amount);
  if (!Number.isFinite(n)) return null;
  return Number.isInteger(n)
    ? `$${n.toLocaleString("en-US")}`
    : `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function placeName(receipt) {
  return receipt?.region_name || receipt?.round_title || "a THRESHOLD funding round";
}

/** Plain-language status for the receipt's verification block. */
export function verificationState(receipt) {
  const v = receipt?.verification ?? {};
  if (v.verified === true) return { key: "verified", label: `Verified on ${v.network || "Solana devnet"}` };
  if (v.verified === false) return { key: "failed", label: "Not verified" };
  return { key: "unchecked", label: receipt?.on_chain ? "On chain, not checked yet" : "Recorded (not on chain)" };
}

export function shareText(receipt) {
  const amount = receiptMoney(receipt?.amount_usd);
  const what = amount ? `I donated ${amount} to ${placeName(receipt)}` : `I donated to ${placeName(receipt)}`;
  const suffix = receipt?.verification?.verified === true ? ", verified on Solana devnet" : "";
  return `${what} through THRESHOLD${suffix}.`;
}

/** Intent links only: the person posts it themselves; the app sends nothing. */
export function shareLinks(receipt, url) {
  const text = shareText(receipt);
  return {
    x: `https://x.com/intent/post?text=${encodeURIComponent(text)}&url=${encodeURIComponent(url)}`,
    linkedin: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`,
  };
}

/** Copyable HTML: the badge image linking to the receipt page. All values escaped. */
export function buildBadgeSnippet({ id, receipt, origin, apiUrl } = {}) {
  const page = receiptPageUrl(id, { origin });
  const badge = receiptBadgeUrl(id, { origin, apiUrl });
  if (!page || !badge) return "";
  const alt = `THRESHOLD donation receipt: ${placeName(receipt)}`;
  return (
    `<a href="${escapeAttr(page)}" target="_blank" rel="noopener">` +
    `<img src="${escapeAttr(badge)}" alt="${escapeAttr(alt)}" height="22"></a>`
  );
}
