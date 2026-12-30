// Backend-shaped answers for the data-fingerprint endpoints, made by
// backend/services/data_attestation.py from three Mauna Loa CO2 rows.
export const proofFixture = {
  source: "noaa_gml_co2",
  region_id: "global",
  date: "2026-11-28",
  columns: ["ppm"],
  canonical: '{"date":"2026-11-28","ppm":424.100000,"region_id":"global","source":"noaa_gml_co2"}',
  values: { ppm: 424.1 },
  leaf: "67b660912cd933dc1d79511bd6aeffa2116ffd1ae4bdc27053af934f4f53772e",
  leaf_index: 1,
  proof: [
    { side: "left", hash: "16672f5f6c7aa2e9781ed7e307f35c14dc471ae7bbf94eb3c4c342ef975d0307" },
    { side: "right", hash: "902f2faa76842cd39d525fc3469454daa8204bc7ad39884c75704315a3582a0d" },
  ],
  root: "964ab509fe50b15e087b80040def527be3e9d0855190454858877f8f160edc5a",
  attestation: {
    id: "dr_fixture.noaa_gml_co2.global",
    run_id: "dr_fixture",
    source: "noaa_gml_co2",
    region_id: "global",
    row_count: 3,
    root: "964ab509fe50b15e087b80040def527be3e9d0855190454858877f8f160edc5a",
    run_leaf: "ead6b9a844a116c0e1881f5ebcd26289668fe844f1df039c3d9428b02533b1af",
    fetched_at: "2026-12-01T00:00:00+00:00",
    date_from: "2026-11-27",
    date_to: "2026-11-29",
    fetch_urls: ["https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.csv"],
    columns: ["ppm"],
    canon_version: 1,
  },
  run_leaf: "ead6b9a844a116c0e1881f5ebcd26289668fe844f1df039c3d9428b02533b1af",
  run_proof: [],
  run: {
    run_id: "dr_fixture",
    fetched_at: "2026-12-01T00:00:00+00:00",
    created_at: "2026-12-01T00:00:05+00:00",
    run_root: "ead6b9a844a116c0e1881f5ebcd26289668fe844f1df039c3d9428b02533b1af",
    attestation_count: 1,
    row_count: 3,
    status: "not_on_chain",
    on_chain: false,
    tx_signature: null,
    explorer_url: null,
    canon_version: 1,
  },
  current_values: { ppm: 424.1 },
  current_matches: true,
};

export const runsFixture = {
  items: [
    proofFixture.run,
    {
      ...proofFixture.run,
      run_id: "dr_onchain",
      fetched_at: "2026-11-30T00:00:00+00:00",
      status: "submitted_on_chain",
      on_chain: true,
      tx_signature: "5".repeat(88),
      explorer_url: `https://explorer.solana.com/tx/${"5".repeat(88)}?cluster=devnet`,
    },
  ],
};

export const latestRunFixture = {
  ...proofFixture.run,
  run_root_recomputed_matches: true,
  attestations: [proofFixture.attestation],
};
