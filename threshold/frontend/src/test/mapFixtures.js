// Shapes mirror backend/services/map_layers.py (GET /api/v1/map/layers, /map/history).

const f = (id, coords, properties) => ({
  type: "Feature",
  id,
  geometry: coords ? { type: "Point", coordinates: coords } : null,
  properties,
});

const layer = (id, title, features, extra = {}) => ({
  id,
  title,
  description: `${title} description.`,
  optional: false,
  source: "test",
  as_of: null,
  type: "FeatureCollection",
  count: features.length,
  unplaced: features.filter((x) => x.geometry == null).length,
  features,
  error: null,
  ...extra,
});

export const mapLayersPayload = {
  type: "ThresholdMapLayers",
  generated_at: "2026-12-30T00:00:00Z",
  cache_seconds: 60,
  layers: [
    layer("regions", "Regions", [
      f("region:great_barrier_reef", [147.7, -18.3], {
        kind: "region", region_id: "great_barrier_reef", name: "Great Barrier Reef", score: 8.4, level: "critical",
        trend: { direction: "rising", delta: 0.42, window_days: 30 }, data_coverage: 0.62, days_to_threshold: 120,
        primary_threat: "thermal", date: "2026-12-28", source: "THRESHOLD score", source_url: null,
      }),
      f("region:baltic_sea", [20.0, 58.0], {
        kind: "region", region_id: "baltic_sea", name: "Baltic Sea", score: null, level: "no_data", trend: null,
        data_coverage: null, days_to_threshold: null, date: null, source: "THRESHOLD score", source_url: null,
      }),
    ]),
    layer("crw_stations", "Coral Reef Watch stations", [
      f("station:northern_gbr", [145.3, -14.5], {
        kind: "crw_station", station: "northern_gbr", name: "Northern GBR", region_id: "great_barrier_reef",
        region_name: "Great Barrier Reef", dhw: 6.2, alert_level: 3, alert_label: "Alert Level 1", sst_anomaly: 1.4,
        values_are_region_combined: false, position_basis: "station file polygon centre", date: "2026-12-28",
        source: "noaa_crw", source_url: "https://coralreefwatch.noaa.gov/product/vs/data/northern_gbr.txt",
      }),
      f("station:no_position", null, {
        kind: "crw_station", station: "no_position", name: "no_position", region_id: "great_barrier_reef",
        dhw: null, alert_level: null, alert_label: null, sst_anomaly: null, values_are_region_combined: false,
        position_basis: null, date: "2026-12-28", source: "noaa_crw", source_url: "javascript:alert(1)",
      }),
    ]),
    layer("funding_rounds", "Open funding rounds", [
      f("round:round_gbr", [147.7, -18.3], {
        kind: "funding_round", round_id: "round_gbr", title: "Reef heat response", region_id: "great_barrier_reef",
        region_name: "Great Barrier Reef", status: "active", target_usd: 100000, raised_usd: 25000, gap_usd: 75000,
        deadline: "2027-03-01", position_basis: "region centre", date: "2027-03-01", date_kind: "deadline",
        source: "THRESHOLD funding_rounds table", source_url: null,
      }),
    ]),
    layer("donations", "Recent donations", [
      f("donation:solana_pay:ctb_1", [147.7, -18.3], {
        kind: "donation", round_id: "round_gbr", amount_usd: 25, time: "2026-12-02T10:00:00Z", time_kind: "paid",
        rail: "solana_pay", receipt_id: "ctb_1", region_id: "great_barrier_reef", region_name: "Great Barrier Reef",
        position_basis: "region centre of the round", date: "2026-12-02", source: "solana_pay_donations", source_url: null,
      }),
    ]),
    layer("bleaching_events", "Past bleaching events", []),
  ],
  skipped: [{ id: "verified_ngos", title: "Verified NGOs", reason: "feature not installed" }],
  history: { available: true, start: "2016-01-01", end: "2016-01-31", days: 31, source: "region_history test" },
};

export const historyDay = (date, score = 7.4) => ({
  date,
  range: mapLayersPayload.history,
  regions: [
    { region_id: "great_barrier_reef", name: "Great Barrier Reef", score, level: "critical", date },
    { region_id: "baltic_sea", name: "Baltic Sea", score: null, level: "no_data", date: null },
  ],
});
