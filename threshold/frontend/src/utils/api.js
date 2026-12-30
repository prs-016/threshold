import { API_URL } from "../config";
import { reportApiResponse } from "../pwa/offlineState";

export class ApiError extends Error {
  constructor(message, { status, path, detail } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.path = path;
    this.detail = detail;
  }
}

/**
 * fetch() wrapper for the THRESHOLD API.
 * Options are spread first so the merged headers object is never overwritten
 * by a caller-supplied `headers` key.
 */
export async function request(path, options = {}) {
  const { headers, ...rest } = options;
  const response = await fetch(`${API_URL}${path}`, {
    ...rest,
    headers: {
      ...(rest.body != null ? { "Content-Type": "application/json" } : {}),
      Accept: "application/json",
      ...(headers || {}),
    },
  });
  // Offline banner: the service worker flags responses served from its saved copy.
  reportApiResponse(`${API_URL}${path}`, response);

  if (!response.ok) {
    let detail;
    try {
      const body = await response.json();
      detail = typeof body?.detail === "string" ? body.detail : undefined;
    } catch {
      // non-JSON error body
    }
    throw new ApiError(detail || `API request failed for ${path}: ${response.status}`, {
      status: response.status,
      path,
      detail,
    });
  }

  if (response.status === 204) {
    return null;
  }
  return response.json();
}

const post = (path, payload) => request(path, { method: "POST", body: JSON.stringify(payload) });

export const api = {
  getRegions: () => request("/api/v1/regions"),
  getRegion: (id) => request(`/api/v1/regions/${encodeURIComponent(id)}`),
  getRegionScore: (id) => request(`/api/v1/regions/${encodeURIComponent(id)}/score`),
  getRegionTrajectory: (id) => request(`/api/v1/regions/${encodeURIComponent(id)}/trajectory`),
  getStressSignals: (id) => request(`/api/v1/regions/${encodeURIComponent(id)}/stress-signals`),
  getBioOverlay: () => request("/api/v1/regions/bio-overlay"),
  getTriage: (query = "") => request(`/api/v1/triage${query ? `?${query.replace(/^\?/, "")}` : ""}`),
  getTsunamis: () => request("/api/v1/tsunamis"),
  getFundingGap: () => request("/api/v1/funding/gap"),
  getFundingRounds: () => request("/api/v1/funding/rounds"),
  getFundingRound: (id) => request(`/api/v1/funding/rounds/${encodeURIComponent(id)}`),
  contribute: (roundId, payload) => post(`/api/v1/funding/rounds/${encodeURIComponent(roundId)}/contribute`, payload),
  getImpact: () => request("/api/v1/funding/impact"),
  getNews: (regionId) => request(`/api/v1/news/${encodeURIComponent(regionId)}`),
  getCounterfactualCases: () => request("/api/v1/counterfactual/cases"),
  getCounterfactualCase: (caseId) => request(`/api/v1/counterfactual/cases/${encodeURIComponent(caseId)}`),
  getCounterfactualEstimate: (regionId) =>
    request(`/api/v1/counterfactual/estimate/${encodeURIComponent(regionId)}`),
  getTransactions: () => request("/api/v1/fund/transactions"),
  getTransparency: () => request("/api/v1/fund/transparency"),
  getLedger: () => request("/api/v1/fund/ledger"),
  getImpactRounds: () => request("/api/v1/impact/rounds"),
  getImpactRound: (id) => request(`/api/v1/impact/rounds/${encodeURIComponent(id)}`),
  // Same payload as GET /health, but under /api/v1 so a same-origin proxy routes it.
  getHealth: () => request("/api/v1/health"),
  getDataSources: () => request("/api/v1/admin/data-sources"),
  riskQuick: (lat, lon) => post("/api/v1/risk-assessment/quick", { lat, lon }),
  riskEnrich: (lat, lon) => post("/api/v1/risk-assessment/enrich", { lat, lon }),
  // Solana Pay donations (devnet USDC): create a transfer request, then poll its status.
  createSolanaPay: (roundId, payload) =>
    post(`/api/v1/funding/rounds/${encodeURIComponent(roundId)}/solana-pay`, payload),
  getSolanaPayStatus: (reference) => request(`/api/v1/funding/solana-pay/${encodeURIComponent(reference)}`),

  getAlertsStatus: () => request("/api/v1/alerts/status"),
  subscribeAlerts: (payload) => post("/api/v1/alerts/subscribe", payload),

  // Public widget fields (any origin, cached 5 min): id, name, score, alert, coverage, data date.
  getRegionSummary: (id) => request(`/api/v1/regions/${encodeURIComponent(id)}/summary`),

  // Verifiable donation receipt (contribution id or transaction signature).
  getReceipt: (id) => request(`/api/v1/receipts/${encodeURIComponent(id)}`),
  // Donor voting: proposals, single-use nonces, wallet-signed votes, results with every vote.
  getProposals: () => request("/api/v1/proposals"),
  getProposalResults: (id) => request(`/api/v1/proposals/${encodeURIComponent(id)}/results`),
  getVoteNonce: () => request("/api/v1/votes/nonce"),
  castVote: (proposalId, payload) => post(`/api/v1/proposals/${encodeURIComponent(proposalId)}/vote`, payload),
  // Backtest: score lead times before past events (from stored CRW station history).
  getBacktestCases: () => request("/api/v1/backtest/cases"),
  getBacktestCase: (caseId) => request(`/api/v1/backtest/cases/${encodeURIComponent(caseId)}`),
  // Sponsor matching pools: list (query from utils/matching poolsQuery), one pool with its matches, a quote.
  getMatchingPools: (query = "") => request(`/api/v1/matching/pools${query}`),
  getMatchingPool: (id) => request(`/api/v1/matching/pools/${encodeURIComponent(id)}`),
  getMatchingQuote: (roundId, amountUsd) =>
    request(`/api/v1/matching/quote?round_id=${encodeURIComponent(roundId)}&amount_usd=${encodeURIComponent(amountUsd)}`),
  // Map: every layer on the globe in one payload, and region scores on one history day.
  getMapLayers: () => request("/api/v1/map/layers"),
  getMapHistory: (day) => request(`/api/v1/map/history?date=${encodeURIComponent(day)}`),
};

// Weekly region briefs (stored per ISO week; written by Gemini from cited facts, or from a template).
api.getBriefsLatest = () => request("/api/v1/briefs/latest");
api.getRegionBriefLatest = (id) => request(`/api/v1/briefs/regions/${encodeURIComponent(id)}/latest`);
api.getRegionBriefs = (id, limit = 12) =>
  request(`/api/v1/briefs/regions/${encodeURIComponent(id)}?limit=${encodeURIComponent(limit)}`);
// Parametric payouts: a round's triggers, latest readings and check history.
api.getRoundTriggers = (roundId) => request(`/api/v1/triggers/rounds/${encodeURIComponent(roundId)}`);
