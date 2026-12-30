import { isExplorerUrl } from "./ledger";

// Shapes follow GET /api/v1/triggers/rounds/{round_id} (backend/services/oracle.py).

export const METRIC_LABELS = {
  dhw: { short: "DHW", long: "degree heating weeks", unit: "°C-weeks" },
  score: { short: "THRESHOLD score", long: "THRESHOLD score", unit: "" },
  sst_anomaly: { short: "SST anomaly", long: "sea surface temperature anomaly", unit: "°C" },
  bleaching_alert: { short: "bleaching alert level", long: "Coral Reef Watch bleaching alert level", unit: "" },
};

export const DECISION_LABELS = {
  released: "Released",
  would_release: "Would release",
  sent: "Sent, waiting for devnet",
  below_threshold: "Below threshold",
  before_trigger: "Reading older than trigger",
  no_data: "No data",
  already_released: "Already released",
  failed: "Failed",
};

export function metricLabel(metric) {
  return METRIC_LABELS[metric]?.short ?? String(metric ?? "metric");
}

/** Exact US dollars for a payout (no k/M rounding): 2500 -> "$2,500", 12.5 -> "$12.50". */
export function formatUsd(value) {
  const n = Number(value);
  if (value == null || value === "" || !Number.isFinite(n)) return "No data";
  const digits = Number.isInteger(n) ? 0 : 2;
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: 2 });
}

/** A metric value with its unit; null stays "No data". */
export function formatMetricValue(metric, value) {
  const n = Number(value);
  if (value == null || value === "" || !Number.isFinite(n)) return "No data";
  const unit = METRIC_LABELS[metric]?.unit;
  const text = Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0$/, "");
  return unit ? `${text} ${unit}` : text;
}

export function shortWallet(wallet) {
  if (!wallet) return "—";
  const s = String(wallet);
  return s.length > 12 ? `${s.slice(0, 4)}…${s.slice(-4)}` : s;
}

/** "Pays $2,500 to Reef NGO if DHW reaches 8" */
export function triggerSentence(trigger) {
  const who = trigger?.ngo_name || shortWallet(trigger?.ngo_wallet);
  return `Pays ${formatUsd(trigger?.tranche_usdc)} to ${who} if ${metricLabel(trigger?.metric)} reaches ${formatMetricValue(
    null,
    trigger?.threshold
  )}`;
}

export function decisionLabel(decision) {
  return DECISION_LABELS[decision] ?? String(decision ?? "—");
}

/** Only https://explorer.solana.com links from the API are rendered. */
export function safeExplorer(url) {
  return isExplorerUrl(url) ? url : null;
}

/** How far the latest reading is toward the threshold, 0-100, or null. */
export function readingProgress(value, threshold) {
  const v = Number(value);
  const t = Number(threshold);
  if (value == null || threshold == null || !Number.isFinite(v) || !Number.isFinite(t) || t <= 0) return null;
  return Math.max(0, Math.min(100, (v / t) * 100));
}
