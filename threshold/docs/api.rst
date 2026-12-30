API Reference
=============

Application routes live under ``/api/v1``. The OpenAPI schema is at
``/api/v1/openapi.json`` and interactive docs at ``/docs``. Health checks:
``GET /health`` and ``GET /api/v1/health``.

Routes marked **admin** need the ``X-Admin-Token`` header to match the
``ADMIN_TOKEN`` environment variable. The OpenAPI schema is the source of
truth; this page is a map.

Regions
-------

- ``GET /api/v1/regions``: all regions with their current scores.
- ``GET /api/v1/regions/bio-overlay``: biological overlay data for the globe.
- ``GET /api/v1/regions/{region_id}``: region detail.
- ``GET /api/v1/regions/{region_id}/trajectory``: score history and forecast.
- ``GET /api/v1/regions/{region_id}/stress-signals``: the signals behind a score.
  Each row also carries the raw ocean chemistry measured that day
  (``chlorophyll_mg_m3``, ``o2_ml_l``, ``nitrate_umol_l``; null on other days).
- ``/api/v1/regions/{region_id}/score``: score breakdown / rescore for one region
  (rescoring is **admin**). ``inputs_as_of`` gives the measurement date of each
  sparse input (dissolved O2, nitrate anomaly, chlorophyll anomaly) the score used.
- ``GET /api/v1/regions/{region_id}/summary``: **public** widget summary with
  exactly ``id``, ``name``, ``threshold_proximity_score``, ``alert_level``,
  ``data_coverage`` and ``data_as_of`` (values are ``null`` when not measured).
  Sent with ``Cache-Control: public, max-age=300``. This is the only route that
  allows cross-origin ``GET`` from any origin (``Access-Control-Allow-Origin: *``,
  no credentials); every other route keeps the ``CORS_ORIGINS`` allow-list. See
  :doc:`embed`.

Triage and news
---------------

- ``GET /api/v1/triage``: regions ordered by days to threshold.
- ``GET /api/v1/news/attention-gap``: media attention compared with risk.
- ``GET /api/v1/news/{region_id}``: recent coverage for a region.

Funding and fund flows
----------------------

- ``GET /api/v1/funding/gap``: risk compared with committed funding.
- ``GET /api/v1/funding/rounds`` and ``GET /api/v1/funding/rounds/{round_id}``.
- ``POST /api/v1/funding/rounds/{round_id}/contribute``: demo pledge, or a
  Stripe test-mode payment when Stripe keys are set. Recorded on Solana devnet.
  Rate limited per client IP (``CONTRIBUTE_RATE_LIMIT``); 409 after the round deadline.
- ``POST /api/v1/funding/rounds/{round_id}/solana-pay``: a Solana Pay transfer
  request in devnet USDC (URL + reference); same checks and rate limit as
  ``contribute``; 409 when Solana Pay is not configured or the RPC is not devnet.
- ``GET /api/v1/funding/solana-pay/{reference}``: ``pending``, ``paid`` or
  ``expired``; confirms the transfer on chain (see :doc:`blockchain`).
- ``GET /api/v1/funding/impact``: outcomes of funded rounds.
- ``POST /api/v1/fund/rounds``: create a funding round (**admin**).
- ``POST /api/v1/fund/disburse/{round_id}/{tranche}``: release a tranche (**admin**).
- ``GET /api/v1/fund/transactions``: ledger entries with explorer links.
- ``GET /api/v1/fund/ledger``: recent on-chain records (``record_type`` program, memo or mock).
- ``POST /api/v1/admin/chain/init-round/{round_id}``: open a round in the Anchor program (**admin**).
- ``GET /api/v1/fund/transparency``: totals for the transparency view.
- ``GET /api/v1/receipts/{id}``: a donation receipt by contribution id or
  transaction signature, with an on-chain ``verification`` block (see
  :doc:`receipts`). 404 for an unknown id. Never includes donor data.
- ``GET /api/v1/receipts/{id}/badge.svg``: embeddable SVG badge for that
  receipt (``Cache-Control: public, max-age=600``).

Matching pools
--------------

See :doc:`matching`.

- ``GET /api/v1/matching/pools``: every pool with live progress (``?round_id=``
  or ``?region_id=`` to filter).
- ``GET /api/v1/matching/pools/{pool_id}``: one pool with every match and its settlement.
- ``GET /api/v1/matching/quote?round_id=&amount_usd=``: what active pools would add to a donation now.
- ``POST /api/v1/matching/pools`` (**admin**): create a pool (sponsor, wallets, region or round,
  ratio, cap, start and end).
- ``POST /api/v1/matching/pools/{pool_id}/close`` (**admin**) and ``.../sync`` (**admin**).
- ``POST /api/v1/matching/pools/{pool_id}/settle`` (**admin**): ``{"signature": "..."}``; the
  sponsor's devnet USDC transfer to the NGO is checked on devnet before the matches are marked paid.

Impact (Solana-verified rounds)
-------------------------------

- ``GET /api/v1/impact/rounds``: every funding round with raised/target,
  tranche timeline, progress reports, impact scores and charity wallets, and a
  ``source`` of ``chain``, ``database`` or ``unavailable``. Chain reads are
  cached for 60 s.
- ``GET /api/v1/impact/rounds/{round_id}``: one round, plus its ledger records
  with Explorer links. 404 for an unknown round.
- ``POST /api/v1/impact/rounds/{round_id}/progress-report`` (**admin**):
  ``{"report_hash": "...", "report_url": "https://..."}`` (either one).
  Runs ``submit_progress_report`` on devnet, else a memo or mock record.
  409 before the first tranche or when every released tranche has a report.
- ``POST /api/v1/impact/rounds/{round_id}/impact`` (**admin**):
  ``{"pre_score": 0-100, "post_score": 0-100}``. Runs ``record_impact`` on
  devnet, else a memo or mock record. 409 before the first tranche.

Counterfactuals and charities
-----------------------------

- ``GET /api/v1/counterfactual/cases`` and ``GET /api/v1/counterfactual/cases/{case_id}``.
- ``GET /api/v1/counterfactual/estimate/{region_id}``: prevention vs recovery cost.
- ``GET /api/v1/charities`` and ``GET /api/v1/charities/{ein}``.

Risk assessment
---------------

- ``POST /api/v1/risk-assessment/quick``: model-only risk score for a location.
- ``POST /api/v1/risk-assessment/enrich``: adds news context and charity
  suggestions through Gemini; falls back to a model-only answer with no key.

Tsunamis and tour
-----------------

- ``GET /api/v1/tsunamis``: historical tsunami events for the globe layer.
- ``GET /api/v1/tour/steps``: guided tour step metadata.
- ``GET /api/v1/tour/narration``: tour audio from ElevenLabs when a key is set.

Admin
-----

- ``GET /api/v1/admin/data-sources``: data source statistics.
- ``GET /api/v1/admin/solana-status``: server signer status and devnet balance.
- ``GET /api/v1/admin/whoami`` (**admin**): ``{"ok": true}`` for a valid token, the same 403
  as other admin routes otherwise. The ``/admin`` page uses it to check a token.
- ``POST /api/v1/admin/refresh-data`` and ``POST /api/v1/admin/refresh-data/sync`` (**admin**).
- ``POST /api/v1/admin/score-update`` and ``POST /api/v1/admin/score-update/sync`` (**admin**):
  rescore every region, then run the threshold-alert evaluator.

Alerts
------

See :doc:`alerts` for the full behaviour.

- ``GET /api/v1/alerts/status``: which channels this server offers.
- ``POST /api/v1/alerts/subscribe``: ``{region_id, channel, target, threshold}``;
  ``region_id`` may be ``"all"``. Rate-limited per IP.
- ``GET /api/v1/alerts/verify/{token}``: confirm an email subscription.
- ``GET`` or ``POST /api/v1/alerts/unsubscribe/{token}``: delete a subscription.
- ``GET /api/v1/alerts``: subscriptions (masked) and recent alert events (**admin**).
- ``POST /api/v1/alerts/{subscription_id}/activate``: verify a stored webhook
  with a signed test POST and turn it on (**admin**).

Donor voting
------------

See :doc:`voting` for the signed message and the weight rule.

- ``GET /api/v1/votes/nonce``: a single-use nonce (5 minutes) and the server
  time to sign as ``issued``. Rate-limited per IP.
- ``GET /api/v1/proposals``: every proposal with its status
  (``upcoming``, ``open``, ``closed``) and weighted tally.
- ``GET /api/v1/proposals/{proposal_id}``: one proposal with its tally.
- ``GET /api/v1/proposals/{proposal_id}/results``: the tally plus every vote
  (wallet, option, weight, signature, signed text).
- ``POST /api/v1/proposals`` (**admin**): ``{question, description?, options
  (2-6), opens_at?, closes_at}``.
- ``POST /api/v1/proposals/{proposal_id}/close`` (**admin**): close now.
- ``POST /api/v1/proposals/{proposal_id}/vote``: ``{wallet, option_id, nonce,
  issued, signature}`` (base58 ed25519 signature from the wallet's
  ``signMessage``).

Backtest
--------

Reads ``region_history`` (full NOAA Coral Reef Watch station history, filled by
the backtest ingest) and the reference event dates in
``threshold/data/backtest_events.json``. Nothing is filled in: a case with no
stored history reports ``status: "no_history"`` and null numbers.

- ``GET /api/v1/backtest/cases``: ``{history_available, history_fetched_at,
  history_rows, window_days, watch_score, critical_score, method, message,
  cases, not_backtested}``. Each case has ``onset_date``, ``event_end_date``,
  ``window_start`` (onset minus ``window_days``, 180), ``status`` (``ok``,
  ``partial``, ``no_history`` or ``no_scores``), ``message``, ``watch`` and
  ``critical`` (``{threshold, crossed, first_crossed, lead_days,
  above_at_window_start}``), ``peak_dhw`` / ``peak_dhw_date``, ``peak_score``,
  ``score_at_onset``, ``days_expected``, ``days_with_data``,
  ``days_scored_before_onset``, ``mean_coverage``, ``stations``, ``source``
  (agency report) and ``source_url`` (null until a checked link is added).
  ``lead_days`` = onset minus the first day in the window with a score at or
  above the level; ``above_at_window_start`` means the score was already there
  on the window's first scored day, so the real lead is at least that long.
- ``GET /api/v1/backtest/cases/{case_id}``: the same fields plus ``series``,
  one entry per stored day from ``window_start`` to ``event_end_date``:
  ``{date, score, dhw, baa, sst_anomaly, coverage}``. 404 for an unknown case.
- ``POST /api/v1/admin/ingest?backtest=true`` (**admin**): an ingestion run
  that also stores each station's full file in ``region_history`` (combine with
  ``sync=true`` to wait). ``INGEST_BACKTEST_HISTORY=1`` does this on every run.

Open data: feeds and exports
----------------------------

See :doc:`open-data`. All public, read-only and readable from any origin.

- ``GET /api/v1/feeds/status.json``: JSON Feed 1.1 of region status changes
  (``?region=<id>``, ``?limit=1..500``, default 100).
- ``GET /api/v1/feeds/status.rss``: the same items as RSS 2.0.
- ``GET /api/v1/export/regions/{region_id}.csv`` and ``.json``: the region's
  stored time series, every column (``?from=YYYY-MM-DD&to=YYYY-MM-DD``).
- ``GET /api/v1/export/regions/{region_id}/meta.json``: columns, units, sources
  and licence notes.
- ``GET /api/v1/export/all.zip``: every region's CSV plus ``manifest.json``.

Data fingerprints
-----------------

See :doc:`verification`. Public and read-only (GET readable from any origin).

- ``GET /api/v1/attestations``: Merkle roots per source and region per run
  (``?source``, ``?region``, ``?run_id``, ``?limit``, ``?offset``).
- ``GET /api/v1/attestations/runs``, ``/runs/latest``, ``/runs/{run_id}``:
  run roots, row counts, devnet memo signature and explorer link.
- ``GET /api/v1/attestations/proof?source=&region=&date=``: leaf, proof path,
  root and run proof for a stored reading.
- ``GET /api/v1/attestations/{id}`` and ``/{id}/rows``: one attestation and its
  canonical rows.
- ``POST /api/v1/attestations/verify``: check a submitted row and proof (no writes).
- ``GET /api/v1/regions/{region_id}/score`` now also returns
  ``data_attestation`` (the run its inputs came from, or ``null``).

NGO portal
----------

See :doc:`ngos` for the signed messages, statuses and where donations come from.

- ``GET /api/v1/ngos/nonce``: single-use nonce (5 minutes) and server time for
  one wallet-signed registration or sign-in.
- ``POST /api/v1/ngos/register``: apply with legal name, EIN, website, regions,
  optional contact email and description, plus the wallet signature. The EIN
  is checked on ProPublica's Nonprofit Explorer. 201 with the ``pending``
  application.
- ``GET /api/v1/ngos`` (``?region_id=``) and ``GET /api/v1/ngos/{id}``:
  verified NGOs only. Never the contact email.
- ``POST /api/v1/ngos/session``: ``{wallet, nonce, issued, signature}`` to a
  short-lived session token.
- ``GET /api/v1/ngos/me``, ``PATCH /api/v1/ngos/me``,
  ``GET /api/v1/ngos/me/dashboard``, ``GET /api/v1/ngos/me/donations.csv``:
  with ``Authorization: Bearer <token>``.
- ``GET /api/v1/admin/ngos`` and ``POST /api/v1/admin/ngos/{id}/recheck``,
  ``/approve``, ``/reject``, ``/revoke`` (**admin**).

Automatic payouts (parametric triggers)
---------------------------------------

See :doc:`triggers`. Devnet only; nothing is sent without ``ORACLE_KEYPAIR``.

- ``GET /api/v1/triggers``: every trigger with its latest stored reading.
- ``GET /api/v1/triggers/rounds/{round_id}``: a round's triggers, readings,
  trigger and escrow addresses, and check history. 404 for an unknown round.
- ``GET /api/v1/triggers/checks``: checks, newest first (``?round_id=``,
  ``?limit=1..200``).
- ``PUT /api/v1/admin/triggers/{round_id}/{trigger_index}`` (**admin**): store
  a trigger (``metric``, ``threshold``, ``tranche_usdc``, ``ngo_wallet``,
  optional ``ngo_name`` and ``oracle_authority``). 409 once it is on chain.
- ``DELETE /api/v1/admin/triggers/{round_id}/{trigger_index}`` (**admin**).
- ``POST /api/v1/admin/triggers/{round_id}/{trigger_index}/chain`` (**admin**):
  send ``set_trigger`` (devnet, ``SOLANA_KEYPAIR``). Idempotent.
- ``POST /api/v1/admin/triggers/check`` (**admin**): run the oracle now. It
  also runs after every ingestion run (``triggers`` in the ingestion result).

Map
---

See :doc:`map`. Public and read-only.

- ``GET /api/v1/map/layers``: every map layer in one GeoJSON-like payload
  (regions, Coral Reef Watch stations, open funding rounds, active alerts,
  recent paid donations, ocean readings, past bleaching events, and the
  optional verified NGOs and matching pools). Cached for
  ``MAP_LAYERS_CACHE_SECONDS`` (default 60).
- ``GET /api/v1/map/history?date=YYYY-MM-DD``: each region's stored
  ``region_history`` row on that day (nulls where there is none); without
  ``date``, only the stored range.
