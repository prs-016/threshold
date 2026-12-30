import { vi } from "vitest";

// Shapes mirror backend/models/*.py so the UI is tested against the real contract.
export const SIG = "5VERv8NMvzbJMEkV8xnrLkEaWRtSz9CosKDYjCJjBRnbJLgp8uirBgmQpjKhoR4tjF3ZpRzrFmBV6UjKdiSZkQUW";

export const regions = [
  {
    id: "great_barrier_reef",
    name: "Great Barrier Reef",
    lat: -18.3,
    lon: 147.7,
    threshold_proximity_score: 8.4,
    days_to_threshold: 120,
    funding_gap: 9_000_000,
    primary_threat: "thermal",
    alert_level: "critical",
    population_affected: 1_000_000,
    primary_driver: "SST anomaly +1.6°C",
  },
  {
    id: "gulf_of_mexico",
    name: "Gulf of Mexico",
    lat: 27.0,
    lon: -90.0,
    threshold_proximity_score: 6.1,
    days_to_threshold: 300,
    funding_gap: 4_000_000,
    primary_threat: "hypoxia",
    alert_level: "warning",
    population_affected: 2_000_000,
    primary_driver: "Dissolved oxygen falling",
  },
];

export const regionDetail = {
  ...regions[0],
  trend_summary: "Warming fast",
  latest_sst_anomaly: 1.6,
  latest_o2_current: 4.2,
  latest_chlorophyll_anomaly: 0.3,
  active_situation_reports: 2,
  latest_co2_ppm: 421.5,
  latest_dhw: 6.2,
  latest_bleaching_alert: 2,
  latest_nitrate_anomaly: 0.12,
};

export const triage = regions.map((r) => ({
  id: r.id,
  name: r.name,
  current_score: r.threshold_proximity_score,
  days_to_threshold: r.days_to_threshold,
  funding_gap: r.funding_gap,
  threat_type: r.primary_threat,
  population_affected: r.population_affected,
  impact_value: 1.2,
  primary_driver: r.primary_driver,
}));

export const rounds = [
  {
    id: "round_gbr_1",
    region_id: "great_barrier_reef",
    region_name: "Great Barrier Reef",
    title: "Reef heat response",
    target_amount: 500_000,
    raised_amount: 125_000,
    status: "active",
    deadline: "2027-03-01",
    cost_multiplier: 7.5,
    threat_type: "thermal",
  },
];

export const fundingGap = regions.map((r) => ({
  region_id: r.id,
  name: r.name,
  threshold_score: r.threshold_proximity_score,
  funding_gap: r.funding_gap,
  threat_type: r.primary_threat,
  population_affected: r.population_affected,
  attention_gap: 0.4,
  coverage_ratio: 0.2,
  primary_driver: r.primary_driver,
}));

export const impact = [
  {
    case_id: "case_1",
    region_id: "great_barrier_reef",
    event_name: "2016 mass bleaching",
    prevention_cost: 40_000_000,
    recovery_cost: 600_000_000,
    cost_multiplier: 15,
  },
];

export const transactions = [
  {
    tx_hash: SIG,
    round_id: "round_gbr_1",
    tranche: 0,
    amount_usdc: 50,
    timestamp: "2026-12-01T10:00:00Z",
    status: "confirmed",
    from_wallet: "donor",
    to_wallet: "fund",
    memo: "Reef_heat_response_contribution",
  },
  {
    tx_hash: "local-abc123",
    round_id: "round_gbr_1",
    tranche: 0,
    amount_usdc: 2_500_000,
    timestamp: "2026-12-02T10:00:00Z",
    status: "mock",
    from_wallet: "donor",
    to_wallet: "fund",
    memo: "Reef_heat_response_contribution",
  },
];

export const cases = [
  { ...impact[0], year_crossed: 2016 },
];

export const caseDetail = {
  ...cases[0],
  early_warning_date: "2015-06-01",
  threshold_crossed_date: "2016-03-01",
  data_source: "NOAA Coral Reef Watch: https://coralreefwatch.noaa.gov",
  timeline: [
    { date: "2015-06-01", event: "Early warning", score: 6.0 },
    { date: "2016-03-01", event: "Threshold crossed", score: 9.1 },
  ],
};

export const estimate = {
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  prevention_cost_usd: 12_000_000,
  recovery_cost_usd: 90_000_000,
  cost_multiplier: 7.5,
  optimal_intervention_type: "thermal mitigation",
  prevention_breakdown: { monitoring: 2_000_000 },
  recovery_breakdown: { tourism_loss: 60_000_000 },
};

export const routes = {
  "/api/v1/regions": regions,
  "/api/v1/regions/great_barrier_reef": regionDetail,
  "/api/v1/regions/great_barrier_reef/trajectory": { region_id: "great_barrier_reef", days_to_threshold: 120, trajectory: [] },
  "/api/v1/regions/great_barrier_reef/stress-signals": [
    { date: "2026-11-01", sst_anomaly: 1.2, o2_current: 4.5, chlorophyll_anomaly: 0.2 },
    { date: "2026-12-01", sst_anomaly: 1.6, o2_current: 4.2, chlorophyll_anomaly: 0.3 },
  ],
  "/api/v1/regions/bio-overlay": [],
  "/api/v1/triage": triage,
  "/api/v1/tsunamis": [],
  "/api/v1/funding/gap": fundingGap,
  "/api/v1/funding/rounds": rounds,
  "/api/v1/funding/impact": impact,
  "/api/v1/fund/transactions": transactions,
  "/api/v1/fund/transparency": { total_volume_usd: 125_000, total_transactions: 2, smart_contract_address: "" },
  "/api/v1/charities": [{ ein: "12-3456789", name: "Reef Trust", overall_score: 92 }],
  "/api/v1/news/great_barrier_reef": [],
  "/api/v1/news/attention-gap": [],
  "/api/v1/counterfactual/cases": cases,
  "/api/v1/counterfactual/cases/case_1": caseDetail,
  "/api/v1/counterfactual/estimate/great_barrier_reef": estimate,
  "/api/v1/funding/rounds/round_gbr_1/contribute": { status: "demo_pledge", round_id: "round_gbr_1", amount_usd: 50, solana_tx_hash: SIG, blockchain_status: "confirmed" },
  "/api/v1/admin/data-sources": { sources: [{ name: "CalCOFI", status: "live", rows: 1200 }], snowflake_database: null },
};

/** fetch() stub that answers from `table` by pathname; unknown paths get 404. */
export function makeFetch(table = routes, { onRequest } = {}) {
  return vi.fn(async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, "http://localhost");
    onRequest?.(url, init);
    const body = table[url.pathname];
    if (body === undefined) {
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404, headers: { "Content-Type": "application/json" } });
    }
    const value = typeof body === "function" ? body(url, init) : body;
    return new Response(JSON.stringify(value), { status: 200, headers: { "Content-Type": "application/json" } });
  });
}
