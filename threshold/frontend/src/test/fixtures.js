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
    data_coverage: 0.62,
    data_as_of: "2026-12-28",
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
    alert_level: "high",
    population_affected: null,
    primary_driver: "Degree heating weeks 4.1",
    data_coverage: 0.4,
    data_as_of: "2026-12-27",
  },
  // A region no ingested source measures yet: every derived value is null.
  {
    id: "baltic_sea",
    name: "Baltic Sea",
    lat: 58.0,
    lon: 20.0,
    threshold_proximity_score: null,
    days_to_threshold: null,
    funding_gap: 3_000_000,
    primary_threat: "hypoxia",
    alert_level: "no_data",
    population_affected: null,
    primary_driver: null,
    data_coverage: null,
    data_as_of: null,
  },
];

export const regionDetail = {
  ...regions[0],
  trend_summary: "Warming fast",
  latest_sst_c: 29.4,
  latest_sst_anomaly: 1.6,
  latest_o2_current: null,
  latest_chlorophyll_anomaly: null,
  active_situation_reports: null,
  latest_co2_ppm: 425.1,
  latest_dhw: 6.2,
  latest_bleaching_alert: 2,
  latest_nitrate_anomaly: null,
  latest_hotspot: 1.1,
  latest_conflict_index: 0.41,
  data_source: "noaa_crw:gbr_north",
  fetched_at: "2026-12-29T06:00:00Z",
};

export const noDataRegionDetail = {
  ...regions[2],
  trend_summary: null,
  latest_sst_c: null,
  latest_sst_anomaly: null,
  latest_o2_current: null,
  latest_chlorophyll_anomaly: null,
  active_situation_reports: null,
  latest_co2_ppm: null,
  latest_dhw: null,
  latest_bleaching_alert: null,
  latest_nitrate_anomaly: null,
  latest_hotspot: null,
  latest_conflict_index: null,
  data_source: null,
  fetched_at: null,
};

export const triage = regions.map((r) => ({
  id: r.id,
  name: r.name,
  current_score: r.threshold_proximity_score,
  days_to_threshold: r.days_to_threshold,
  funding_gap: r.funding_gap,
  threat_type: r.primary_threat,
  population_affected: r.population_affected,
  impact_value: r.population_affected ? r.funding_gap / r.population_affected : null,
  primary_driver: r.primary_driver,
  alert_level: r.alert_level,
  data_coverage: r.data_coverage,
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
    cost_multiplier: null,
    threat_type: "thermal",
    partner_ein: "53-0242652",
    partner_name: "Reef Trust",
  },
];

export const fundingGap = regions.map((r) => ({
  region_id: r.id,
  name: r.name,
  threshold_score: r.threshold_proximity_score,
  funding_gap: r.funding_gap,
  threat_type: r.primary_threat,
  population_affected: r.population_affected,
  attention_gap: r.threshold_proximity_score == null ? null : 0.4,
  coverage_ratio: 0.2,
  primary_driver: r.primary_driver,
  data_coverage: r.data_coverage,
}));

export const impact = [
  {
    case_id: "case_1",
    region_id: "great_barrier_reef",
    event_name: "2016 mass bleaching",
    prevention_cost: 40_000_000,
    recovery_cost: 600_000_000,
    cost_multiplier: 15,
    source_url: "https://www.example.org/reef-report",
  },
  {
    case_id: "case_2",
    region_id: "gulf_of_mexico",
    event_name: "2017 dead zone record",
    prevention_cost: null,
    recovery_cost: null,
    cost_multiplier: null,
    source_url: null,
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

export const cases = impact.map((item, i) => ({ ...item, year_crossed: i === 0 ? 2016 : 2017 }));

export const caseDetail = {
  ...cases[0],
  early_warning_date: "2015-06-01",
  threshold_crossed_date: "2016-03-01",
  data_source: "NOAA Coral Reef Watch: https://coralreefwatch.noaa.gov",
  timeline: [
    { date: "2015-06-01", event: "Early warning issued", score: null },
    { date: "2016-03-01", event: "Threshold crossed", score: null },
  ],
};

export const caseDetailUnsourced = {
  ...cases[1],
  early_warning_date: null,
  threshold_crossed_date: null,
  data_source: null,
  timeline: [],
};

/** No sourced case costs for this region: the backend says so instead of inventing numbers. */
export const estimate = {
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  available: false,
  note: "No sourced prevention or recovery costs for this region yet.",
  prevention_cost_usd: null,
  recovery_cost_usd: null,
  cost_multiplier: null,
  optimal_intervention_type: null,
  prevention_breakdown: {},
  recovery_breakdown: {},
  source_url: null,
};

export const sourcedEstimate = {
  ...estimate,
  available: true,
  note: null,
  prevention_cost_usd: 12_000_000,
  recovery_cost_usd: 90_000_000,
  cost_multiplier: 7.5,
  source_url: "https://www.example.org/costs",
};

export const charities = [
  {
    ein: "53-0242652",
    name: "Reef Trust",
    overall_score: null,
    region_id: "great_barrier_reef",
    source: "registry",
    verified: true,
    score_source: null,
    verified_name: "REEF TRUST INC",
    city: "Arlington",
    state: "VA",
    ruling_year: 1985,
    latest_revenue: 1_250_000,
    latest_revenue_year: 2023,
    verified_at: "2026-12-29T06:00:00Z",
    verification_url: "https://projects.propublica.org/nonprofits/organizations/530242652",
  },
];

/** RegionScore for a scored region (heuristic, partial coverage). */
export const regionScore = {
  region_id: "great_barrier_reef",
  threshold_proximity_score: 7.94,
  method: "heuristic",
  method_note: "ThresholdNet needs every input; 3 are missing",
  model_available: true,
  as_of: "2026-12-28",
  window_days: 30,
  alert_level: "critical",
  data_coverage: 0.62,
  missing_inputs: ["dissolved oxygen", "chlorophyll anomaly", "nitrate anomaly"],
  components: [
    { key: "thermal", label: "SST anomaly", value: 1.6, detail: "+1.60 °C" },
    { key: "oxygen", label: "Dissolved oxygen", value: null, detail: "no data" },
  ],
};

export const dataSources = {
  sources: [
    {
      source: "noaa_crw",
      name: "NOAA Coral Reef Watch 5km virtual stations",
      provider: "NOAA Coral Reef Watch",
      metrics: "SST · SST anomaly · HotSpot · Degree Heating Weeks · Bleaching Alert Area",
      url: "https://coralreefwatch.noaa.gov/product/vs/data/",
      storage: "sqlite",
      rows: 1200,
      status: "live",
      last_attempt: "2026-12-29T06:00:00Z",
      last_success: "2026-12-29T06:00:00Z",
      last_error: null,
    },
    {
      source: "gdelt_doc",
      name: "GDELT DOC 2.0 news volume and tone",
      provider: "The GDELT Project",
      metrics: "Article counts · average tone",
      url: "javascript:alert(1)",
      storage: "sqlite",
      rows: null,
      status: "error",
      last_attempt: "2026-12-29T06:00:00Z",
      last_success: null,
      last_error: "HTTP 429",
    },
  ],
  database: "sqlite",
  data_mode: "live",
  last_data_refresh: "2026-12-29T06:00:00Z",
  ingest_running: false,
  snowflake_database: null,
};

export const routes = {
  "/api/v1/regions": regions,
  "/api/v1/regions/great_barrier_reef": regionDetail,
  "/api/v1/regions/baltic_sea": noDataRegionDetail,
  "/api/v1/regions/great_barrier_reef/trajectory": { region_id: "great_barrier_reef", days_to_threshold: 120, trajectory: [] },
  "/api/v1/regions/baltic_sea/trajectory": { region_id: "baltic_sea", days_to_threshold: null, crossing_date: null, trajectory: [] },
  "/api/v1/regions/great_barrier_reef/stress-signals": [
    { date: "2026-11-01", sst_anomaly: 1.2, sst_c: 28.9, dhw_current: 4.1, o2_current: null, chlorophyll_anomaly: null, threshold_proximity_score: 7.6, source: "noaa_crw:gbr_north" },
    { date: "2026-12-01", sst_anomaly: 1.6, sst_c: 29.4, dhw_current: 6.2, o2_current: null, chlorophyll_anomaly: null, threshold_proximity_score: 8.4, source: "noaa_crw:gbr_north" },
  ],
  "/api/v1/regions/baltic_sea/stress-signals": [],
  "/api/v1/regions/bio-overlay": [
    { lat: -18.3, lng: 147.7, date: "2026-12-28", chlorophyll_anomaly: null, o2_current: null, sst_anomaly: 1.6, sst_c: 29.4, dhw_current: 6.2, region_id: "great_barrier_reef", region_name: "Great Barrier Reef" },
  ],
  "/api/v1/triage": triage,
  "/api/v1/tsunamis": [],
  "/api/v1/funding/gap": fundingGap,
  "/api/v1/funding/rounds": rounds,
  "/api/v1/funding/impact": impact,
  "/api/v1/fund/transactions": transactions,
  "/api/v1/fund/transparency": { total_volume_usd: 125_000, total_transactions: 2, smart_contract_address: "" },
  "/api/v1/charities": charities,
  "/api/v1/news/great_barrier_reef": [
    { id: "n1", title: "Reef heat stress spreads", source_type: "gdelt", source_org: "abc.net.au", date: "2026-12-27", body_summary: null, url: "https://www.abc.net.au/news/reef", urgency_score: null, disaster_type: null },
  ],
  "/api/v1/news/baltic_sea": [],
  "/api/v1/news/attention-gap": [],
  "/api/v1/counterfactual/cases": cases,
  "/api/v1/counterfactual/cases/case_1": caseDetail,
  "/api/v1/counterfactual/cases/case_2": caseDetailUnsourced,
  "/api/v1/counterfactual/estimate/great_barrier_reef": estimate,
  "/api/v1/counterfactual/estimate/baltic_sea": { ...estimate, region_id: "baltic_sea", region_name: "Baltic Sea" },
  "/api/v1/funding/rounds/round_gbr_1/contribute": { status: "demo_pledge", round_id: "round_gbr_1", amount_usd: 50, solana_tx_hash: SIG, blockchain_status: "confirmed" },
  "/api/v1/admin/data-sources": dataSources,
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
