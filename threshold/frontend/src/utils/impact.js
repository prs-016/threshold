import { safeHttpUrl } from "./format";
import { isExplorerUrl } from "./ledger";

// Shapes follow GET /api/v1/impact/rounds and /api/v1/impact/rounds/{id}
// (backend/models/impact.py). source: "chain" | "database" | "unavailable".

export const SOURCE_LABELS = {
  chain: "Verified on Solana devnet",
  database: "App database",
  unavailable: "Chain unavailable",
};

/** Raised as a 0-100 percent of target, or null when either is missing or the target is 0. */
export function progressPercent(raised, target) {
  const r = Number(raised);
  const t = Number(target);
  if (raised == null || target == null || !Number.isFinite(r) || !Number.isFinite(t) || t <= 0) return null;
  return Math.max(0, Math.min(100, (r / t) * 100));
}

export function isChainVerified(round) {
  return round?.source === "chain";
}

export function shortHash(hash, keep = 8) {
  if (!hash) return "—";
  const text = String(hash);
  return text.length > keep * 2 + 3 ? `${text.slice(0, keep)}…${text.slice(-keep)}` : text;
}

/** Explorer link only for https://explorer.solana.com URLs from the API. */
export function explorerLink(value) {
  return isExplorerUrl(value) ? value : null;
}

/** A progress report's own URL, only when it is http(s). */
export function reportLink(entry) {
  return safeHttpUrl(entry?.report_url ?? null);
}

export function releasedCount(round) {
  return (round?.tranches ?? []).filter((t) => t.released).length;
}

export function formatStatus(status) {
  if (!status) return "—";
  const text = String(status).replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
