Data verification: fingerprints on devnet
=========================================

Every reading THRESHOLD stores comes from a public source. Data fingerprints
let anyone check that a stored reading is exactly what the source gave on the
day it was fetched, and was not edited afterwards. The method is a Merkle tree
per source and region, one combined root per ingestion run, and that run root
written to Solana devnet in an SPL Memo.

On the site, the Sources page has a **Verify** section: the recent runs with
their devnet links, and a **Check proof** button that hashes a reading in your
browser (Web Crypto API) and walks its proof to the stored roots.

What is fingerprinted
---------------------

After each ingestion run (``backend/ingest/runner.py``, the same run that
``POST /api/v1/admin/ingest`` and ``INGEST_ON_STARTUP`` start), and before
rescoring, the rows that run stored are read back from the database. Each
source owns a fixed set of columns:

.. list-table::
   :header-rows: 1

   * - Source label
     - Table
     - Value columns
     - Rows included
   * - ``noaa_crw``
     - ``region_features``
     - ``sst_c``, ``sst_anomaly``, ``hotspot``, ``dhw_current``, ``bleaching_alert_level``
     - rows whose ``source`` starts ``noaa_crw`` and that this run wrote
   * - ``open_meteo_marine``
     - ``region_features``
     - ``sst_c``
     - rows whose ``source`` is ``open_meteo_marine`` and that this run wrote
       (a day Coral Reef Watch already covers keeps the CRW value, so it is not
       an Open-Meteo reading)
   * - ``noaa_coastwatch_chl``
     - ``region_features``
     - ``chlorophyll_mg_m3``, ``chlorophyll_anomaly``
     - the composite dates this run fetched
   * - ``calcofi_bottle``
     - ``region_features``
     - ``o2_ml_l``, ``nitrate_umol_l``, ``nitrate_anomaly``
     - the cruise dates this run fetched
   * - ``noaa_gml_co2``
     - ``co2_daily``
     - ``ppm``
     - rows this run wrote, region ``global``
   * - ``gdelt_doc``
     - ``gdelt_daily``
     - ``article_count``, ``total_articles``, ``volume_intensity``, ``avg_tone``
     - rows this run wrote

Derived columns (the score, coverage, the joined CO₂ and news-tone proxy) are
not fingerprinted: they are recomputed from these readings and can be redone
from them. GDELT headlines and ProPublica charity checks are not readings and
are not included. Data loaded from a snapshot (``data/snapshot``) was not
fetched by a run, so it has no attestation.

A source and region with no stored rows in a run gets no attestation. A run
that stored nothing gets no run.

Canonical row (version 1)
-------------------------

Each reading becomes one line of text, built by hand so any language can redo
it:

- a JSON object with no whitespace and keys sorted by code point;
- ``source`` (the label above), ``region_id`` (``global`` for CO₂) and
  ``date`` (``YYYY-MM-DD``) as JSON strings. These only ever hold the
  characters ``A-Z a-z 0-9 _ . : -``;
- every value column of that source as a bare number with exactly six digits
  after the point, rounded **half to even** from the exact binary value of the
  stored IEEE 754 double (Python: ``Decimal(x).quantize(Decimal("0.000001"),
  ROUND_HALF_EVEN)``). ``-0.000000`` is written ``0.000000``. A missing or
  non-finite value is ``null``.

Example (Coral Reef Watch, one day)::

    {"bleaching_alert_level":null,"date":"2026-11-01","dhw_current":1.100000,"hotspot":0.000000,"region_id":"great_barrier_reef","source":"noaa_crw","sst_anomaly":0.420000,"sst_c":27.950000}

Its leaf hash is
``41513354d666bb39e127b55182dbbc108331faee84a7dcc0a446338f2616ee93``.

Merkle tree
-----------

One tree per source and region per run, with domain separation so that a row,
an inner node and a run leaf can never hash to the same value:

- leaf = ``SHA-256(0x00 || UTF-8 canonical row)``
- node = ``SHA-256(0x01 || left || right)`` (32-byte hashes, raw bytes)
- leaves are ordered by date. Each level pairs neighbours left to right; a last
  node without a partner moves up to the next level **unchanged** (it is never
  duplicated, so ``[a, b, c]`` and ``[a, b, c, c]`` have different roots).
- a proof is a list of steps from the leaf up, each
  ``{"side": "left" | "right", "hash": "<hex>"}``: ``left`` means
  ``node(sibling, current)``, ``right`` means ``node(current, sibling)``. A level
  where the node had no partner adds no step.

Test vector: the leaves of the strings ``a``, ``b``, ``c`` give root
``36642e73c2540ab121e3a6bf9545b0a24982cd830eb13d3cd19de3ce6c021ec1``
(``node(node(a, b), c)``).

Run root
--------

- run leaf = ``SHA-256(0x02 || UTF-8 summary)``, where the summary uses the
  same rules as a row::

    {"region_id":"great_barrier_reef","root":"<64 hex>","row_count":<int>,"source":"noaa_crw"}

  (``row_count`` is a plain integer.)
- run leaves are ordered by ``(source, region_id)`` and combined with the same
  node rule into the run root.

On devnet
---------

When a devnet signer is configured (``SOLANA_KEYPAIR``, or
``SOLANA_AUTO_AIRDROP=1``, with a devnet or local ``SOLANA_RPC_URL``), the run
root is written with the same SPL Memo code the funding ledger uses
(``services/solana_service.py``, including its devnet-only check). The memo is
compact JSON with sorted keys::

    {"app":"threshold","attestations":<int>,"fetched_at":"<ISO 8601 UTC>","kind":"data_attestation","rows":<int>,"run_id":"dr_<16 hex>","run_root":"<64 hex>","v":1}

The transaction signature is stored on the run. Without a signer (or on a
mainnet URL, which is refused) the run is stored with status
``not_on_chain``; if the RPC fails it is ``rpc_failed``. Either way the roots
are still kept and can be checked against the API. Nothing real is ever sent:
devnet SOL pays the memo fee.

Proof rows are kept for the newest ``ATTESTATION_KEEP_LEAF_RUNS`` runs
(default 10, ``0`` keeps all). Older runs keep their roots and devnet links,
but a proof for them answers 410.

Scores
------

When scores are computed (``score_pipeline.run_score_update``), each region
records the newest attestation run that covers its stored readings
(``regions.attestation_run_id``). ``GET /api/v1/regions/{id}/score`` returns
it as ``data_attestation``: ``run_id``, ``run_root``, ``fetched_at``,
``on_chain``, ``tx_signature``, ``explorer_url`` and ``run_url``. It is
``null`` when the inputs were never attested. Existing fields are unchanged.

For data-triggered payouts, ``services.data_attestation.run_root_bytes()``
returns the newest run root (or a given run's) as 32 raw bytes, or ``None``.

API
---

All public and read-only, readable from any origin (GET):

- ``GET /api/v1/attestations``: attestations, newest first
  (``?source``, ``?region``, ``?run_id``, ``?limit`` up to 500, ``?offset``).
  Each has ``id``, ``run_id``, ``source``, ``region_id``, ``row_count``,
  ``root``, ``run_leaf``, ``fetched_at``, ``date_from``, ``date_to``,
  ``fetch_urls`` (the request URLs the source module builds for that region),
  ``columns``.
- ``GET /api/v1/attestations/runs``: recent runs (``?limit`` up to 200) with
  ``run_root``, counts, ``status``, ``tx_signature``, ``explorer_url`` and the
  memo text.
- ``GET /api/v1/attestations/runs/latest`` and ``/runs/{run_id}``: one run
  with all its attestations and ``run_root_recomputed_matches``.
- ``GET /api/v1/attestations/proof?source=&region=&date=[&run_id=]``: for a
  stored reading, the attested ``canonical`` row and ``values``, the ``leaf``,
  ``proof`` path and ``root``; the run ``run_leaf``, ``run_proof`` and
  ``run``; and ``current_values`` (the reading as stored now) with
  ``current_matches``. Defaults to the newest run holding that reading.
- ``GET /api/v1/attestations/{id}`` and ``/{id}/rows``: one attestation, and
  its canonical rows with their leaf hashes in leaf order.
- ``POST /api/v1/attestations/verify``: send ``{source, region_id, date,
  values, proof, root?, run_proof?}`` (or ``canonical`` text instead of the
  values, and ``run_id`` to pin one run). The server canonicalises, walks the
  path and answers ``leaf``, ``computed_root``, ``root_matches``,
  ``attestation_id``, ``run_root_matches`` and ``valid``. The same rows fetched
  again give the same root, so when several runs hold it the newest run whose
  run root ``run_proof`` reaches is used. It computes only; nothing is written.

Checking it yourself
--------------------

``scripts/verify_data.py`` uses only the Python standard library and imports
nothing from the backend::

    python scripts/verify_data.py --api https://<your-backend> --current

It reads the newest run (or ``--run dr_...``), fetches each attestation's
rows, writes every row out again in canonical form, recomputes each root and
the run root, reads the run's transaction from devnet (``getTransaction``,
``--rpc`` to change the URL) and checks that the memo carries the same run
root. With ``--current`` it also compares the attested readings with what the
open-data export serves now. A reading a newer run replaced shows up as a
difference: check that newer run too. Exit code 0 means every check passed.

What this proves, and what it does not
--------------------------------------

Once a run root is on devnet, nobody (including the operator) can change a
fingerprinted reading of that run without the change showing: its row no longer
hashes to a root that leads to the root in the memo. It does not prove that the
source itself was right, or that the backend stored what the source sent in
the first place: the fingerprint is taken right after the run writes, from
the database. The fetch URLs let you compare a reading with the provider
directly while the provider still serves that day.
