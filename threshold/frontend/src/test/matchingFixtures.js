// Matching pool shaped like GET /api/v1/matching/pools (backend/routers/matching.py PoolOut).
const inDays = (d) => new Date(Date.now() + d * 86400_000).toISOString();

export const activePool = {
  id: "pool_reef",
  sponsor_name: "Reef Sponsor",
  sponsor_wallet: "Sponsor1111111111111111111111111111111111111",
  scope: "round",
  round_id: "round_gbr_1",
  round_title: "Reef heat response",
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  ratio: 1,
  ratio_label: "1:1",
  cap_usd: 1000,
  matched_usd: 250,
  remaining_usd: 750,
  progress: 0.25,
  match_count: 3,
  starts_at: inDays(-2),
  ends_at: inDays(3.5),
  phase: "active",
  status: "open",
};
