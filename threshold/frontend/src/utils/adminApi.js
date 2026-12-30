// Admin API client for the /admin page.
//
// The admin token lives only in sessionStorage (this tab; gone when the tab
// closes, cleared on "Sign out"). It is sent as the X-Admin-Token header and is
// never put in a URL, a cookie, localStorage or a log line.
import { request } from "./api";

export const ADMIN_TOKEN_KEY = "threshold.adminToken";

function storage() {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null; // storage blocked (privacy mode)
  }
}

export function getAdminToken() {
  return storage()?.getItem(ADMIN_TOKEN_KEY) || "";
}

export function setAdminToken(token) {
  storage()?.setItem(ADMIN_TOKEN_KEY, token);
}

export function clearAdminToken() {
  storage()?.removeItem(ADMIN_TOKEN_KEY);
}

const enc = encodeURIComponent;

/** request() with the X-Admin-Token header (the stored token unless one is given). */
export function adminRequest(path, options = {}, token = getAdminToken()) {
  const { headers, ...rest } = options;
  return request(path, { ...rest, headers: { ...(headers || {}), "X-Admin-Token": token } });
}

const adminPost = (path, payload) =>
  adminRequest(path, { method: "POST", ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}) });

export const adminApi = {
  // Token check; takes the candidate token so it is stored only once it works.
  whoami: (token) => adminRequest("/api/v1/admin/whoami", {}, token),

  // Public reads the dashboard shows.
  getDataSources: () => request("/api/v1/admin/data-sources"),
  getSolanaStatus: () => request("/api/v1/admin/solana-status"),
  getFundingRounds: () => request("/api/v1/funding/rounds"),
  getRegions: () => request("/api/v1/regions"),
  getImpactRound: (roundId) => request(`/api/v1/impact/rounds/${enc(roundId)}`),

  // Admin reads.
  listAlerts: () => adminRequest("/api/v1/alerts"),

  // Admin writes (the page confirms each one first).
  runIngest: ({ sync = false } = {}) => adminPost(`/api/v1/admin/ingest${sync ? "?sync=true" : ""}`),
  rescore: ({ sync = false } = {}) => adminPost(`/api/v1/admin/score-update${sync ? "/sync" : ""}`),
  createRound: (payload) => adminPost("/api/v1/fund/rounds", payload),
  disburse: (roundId, tranche) => adminPost(`/api/v1/fund/disburse/${enc(roundId)}/${enc(tranche)}`),
  initRoundOnChain: (roundId) => adminPost(`/api/v1/admin/chain/init-round/${enc(roundId)}`),
  fileProgressReport: (roundId, payload) => adminPost(`/api/v1/impact/rounds/${enc(roundId)}/progress-report`, payload),
  recordImpact: (roundId, payload) => adminPost(`/api/v1/impact/rounds/${enc(roundId)}/impact`, payload),
  activateWebhook: (subscriptionId) => adminPost(`/api/v1/alerts/${enc(subscriptionId)}/activate`),
};

// ── client-side checks that mirror the backend request models ────────────────

/** FundingRoundCreateRequest: title 3-200, 0 < target <= 1e9, ISO deadline (future), optional partner EIN (checked server-side). */
export function validateRoundForm({ region_id, title, target_amount, deadline, partner_ein }, now = new Date()) {
  const errors = {};
  if (!region_id) errors.region_id = "Pick a region.";
  const t = (title || "").trim();
  if (t.length < 3 || t.length > 200) errors.title = "Title must be 3 to 200 characters.";
  const amount = Number(target_amount);
  if (!Number.isFinite(amount) || amount <= 0 || amount > 1_000_000_000) {
    errors.target_amount = "Target must be more than 0 and at most 1,000,000,000 USD.";
  }
  const d = deadline ? new Date(`${deadline}T23:59:59Z`) : null;
  if (!d || Number.isNaN(d.getTime())) errors.deadline = "Pick a deadline date.";
  else if (d.getTime() <= now.getTime()) errors.deadline = "The deadline must be in the future.";
  // partner_ein is checked by the server against the charity registry.
  if ((partner_ein || "").trim().length > 20) errors.partner_ein = "EIN is too long.";
  return errors;
}

/** ProgressReportRequest: report_url (http/https) or report_hash (1-64 ASCII letters/digits). */
export function validateProgressReport({ report_url, report_hash }) {
  const url = (report_url || "").trim();
  const hash = (report_hash || "").trim();
  if (!url && !hash) return "Give a report URL or a report hash.";
  if (url && !/^https?:\/\/\S+$/i.test(url)) return "The report URL must start with http:// or https://.";
  if (url.length > 500) return "The report URL must be at most 500 characters.";
  if (hash && !/^[A-Za-z0-9]{1,64}$/.test(hash)) return "The report hash must be 1-64 letters or digits.";
  return null;
}

/** ImpactScoreRequest: integer scores 0-100. */
export function validateImpactScores({ pre_score, post_score }) {
  for (const [label, v] of [["Before", pre_score], ["After", post_score]]) {
    const n = Number(v);
    if (v === "" || v == null || !Number.isInteger(n) || n < 0 || n > 100) {
      return `${label} score must be a whole number from 0 to 100.`;
    }
  }
  return null;
}

/** First unreleased tranche index (1-3) from an /impact/rounds/{id} body, or null. */
export function nextTranche(impactRound) {
  const steps = Array.isArray(impactRound?.tranches) ? impactRound.tranches : [];
  if (!steps.length) return null;
  const next = [...steps].sort((a, b) => a.index - b.index).find((s) => !s.released);
  return next ? next.index : null;
}
