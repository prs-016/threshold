// NGO portal shapes, mirroring backend/routers/ngos.py (NgoPublic, NgoPrivate, Dashboard).
// Organisation facts are the ProPublica fixture's (backend/tests/fixtures/propublica_orgs.json).
export const WALLET = "GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB";

export const ngoPublic = {
  id: "ngo_0123456789ab",
  name: "World Wildlife Fund",
  ein: "52-1693387",
  website: "https://www.worldwildlife.org",
  description: "Reef and coastal work.",
  regions: [
    { id: "great_barrier_reef", name: "Great Barrier Reef" },
    { id: "gulf_of_mexico", name: "Gulf of Mexico" },
  ],
  city: "Washington",
  state: "DC",
  ntee_code: "C32",
  irs_name: "WORLD WILDLIFE FUND INC",
  propublica_url: "https://projects.propublica.org/nonprofits/organizations/521693387",
  wallet: WALLET,
  verified_at: "2026-12-29T10:00:00.000Z",
  wallet_proof: { message: "THRESHOLD NGO registration\nein:52-1693387", signature: "5sig" },
};

export const ngoPrivate = {
  ...ngoPublic,
  status: "verified",
  status_reason: null,
  ein_check: "matched",
  ein_check_detail: null,
  propublica_checked_at: "2026-12-28T10:00:00+00:00",
  subsection_code: 3,
  contact_email: "grants@example.org",
  created_at: "2026-12-28T10:00:00.000Z",
  updated_at: "2026-12-29T10:00:00.000Z",
  editable: true,
};

export const dashboard = {
  ngo: ngoPrivate,
  donations: [
    {
      receipt_id: "ctb_aaaaaaaaaaaaaaaa",
      contribution_id: "ctb_aaaaaaaaaaaaaaaa",
      kind: "solana_pay",
      via: "partner_round",
      amount_usd: 7.25,
      at: "2026-12-29T12:00:00+00:00",
      round_id: "round_great_barrier_reef",
      round_title: "Reef heat response",
      region_id: "great_barrier_reef",
      region_name: "Great Barrier Reef",
      record_type: "memo",
      record_status: "on_chain",
      tx_hash: "mock_1",
      payment_tx: "5VERv8",
    },
    {
      receipt_id: "ctb_bbbbbbbbbbbbbbbb",
      contribution_id: "ctb_bbbbbbbbbbbbbbbb",
      kind: "round_contribution",
      via: "partner_round",
      amount_usd: 12.5,
      at: "2026-12-28T12:00:00+00:00",
      round_id: "round_gulf_of_mexico",
      round_title: "Gulf hypoxia",
      region_id: "gulf_of_mexico",
      region_name: "Gulf of Mexico",
      record_type: "mock",
      record_status: "mock",
      tx_hash: "mock_2",
      payment_tx: null,
    },
  ],
  totals: {
    total_usd: 19.75,
    count: 2,
    by_region: [
      { region_id: "gulf_of_mexico", region_name: "Gulf of Mexico", amount_usd: 12.5, count: 1 },
      { region_id: "great_barrier_reef", region_name: "Great Barrier Reef", amount_usd: 7.25, count: 1 },
    ],
  },
  regions: [
    {
      id: "great_barrier_reef",
      name: "Great Barrier Reef",
      threshold_proximity_score: 8.4,
      funding_gap: 9_000_000,
      alert_level: "critical",
      days_to_threshold: 120,
      data_as_of: "2026-12-28",
    },
    {
      id: "gulf_of_mexico",
      name: "Gulf of Mexico",
      threshold_proximity_score: null,
      funding_gap: null,
      alert_level: "no_data",
      days_to_threshold: null,
      data_as_of: null,
    },
  ],
  alerts: [
    {
      region_id: "great_barrier_reef",
      region_name: "Great Barrier Reef",
      alert_level: "critical",
      threshold_proximity_score: 8.4,
      data_as_of: "2026-12-28",
      last_crossing_at: "2026-12-27T06:00:00+00:00",
      last_crossing_score: 7.4,
      last_crossing_threshold: 7,
    },
  ],
  payout_wallet_active: true,
  donation_sources: "Contributions to funding rounds that name this NGO's EIN as partner.",
};
