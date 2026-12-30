Solana Integration
==================

THRESHOLD records contributions and tranche releases on Solana devnet. With
``SOLANA_PROGRAM_ID`` set, the backend calls the Anchor program below
(``backend/services/threshold_program.py`` builds the instructions; round and
contribution ids map to u64 by the first 8 bytes of their SHA-256, little-endian).
Otherwise it falls back to the memo ledger. Each record reports ``record_type``:
``program``, ``memo`` or ``mock``.

- ``POST /api/v1/admin/chain/init-round/{round_id}`` (**admin**): opens a DB
  round on chain (40/30/30 tranches, ``CHARITY_WALLETS`` or the signer as a demo
  wallet).
- ``GET /api/v1/fund/ledger``: recent records with Explorer links.
- ``GET /api/v1/impact/rounds`` and ``/impact/rounds/{round_id}``: the public
  impact view, read from each round's account (see below).

Impact page (read from chain)
-----------------------------

``backend/services/impact_service.py`` builds the ``/impact`` page's data. For
each DB round it derives the round PDA (``["round", authority, round_id u64
LE]``), fetches it with ``getAccountInfo`` and decodes it with
``threshold_program.decode_funding_round``, which follows the ``FundingRound``
layout in ``lib.rs`` field for field (``tests/test_impact.py`` checks it
against bytes built from the IDL's type definition). Reads are cached in memory
for 60 seconds, and dropped after an admin write to that round.

- Authority: ``SOLANA_AUTHORITY_PUBKEY`` when set, otherwise the signer's
  pubkey (``SOLANA_KEYPAIR``). A read-only deployment can set only
  ``SOLANA_PROGRAM_ID`` and ``SOLANA_AUTHORITY_PUBKEY``.
- ``source`` on each round: ``chain`` (read from the account), ``database`` (no
  program configured, or the round was never opened on chain; a ``note`` says
  which) or ``unavailable`` (RPC failure or an account that does not decode;
  database values are shown). The frontend's "Verified on Solana devnet" badge
  appears only for ``chain``. After one RPC failure the list view stops
  fetching for that request, so a dead RPC costs one timeout.
- On-chain values: status, raised and target (US cents, shown in dollars),
  deadline, tranches released with the program's exact amounts (floor shares,
  remainder in the last tranche), progress report count and latest hash, pre
  and post impact scores, and charity wallets. Tranche transactions and the
  round's ledger come from ``solana_transactions``.
- Progress report history: the program stores only the count and the latest
  hash, so each report filed through the API is mirrored in
  ``impact_progress_reports``. Reports the program counts with no app record
  (for example the one filed automatically before a tranche release) are listed
  with ``origin: "chain"``.
- Impact scores are never filled in: ``null`` until ``record_impact`` has been
  called (on chain), or recorded through the API's memo/mock fallback (shown as
  not verified on chain).

Admin writes (devnet only, ``X-Admin-Token``):

- ``POST /api/v1/impact/rounds/{round_id}/progress-report`` with
  ``report_hash`` (1-64 ASCII letters/digits, e.g. a sha256 hex or IPFS CID)
  and/or ``report_url``. A URL alone is hashed (sha256 hex of the URL string,
  not of the page it points to). Calls ``submit_progress_report`` when the
  round is deploying on chain and a released tranche has no report yet.
- ``POST /api/v1/impact/rounds/{round_id}/impact`` with ``pre_score`` and
  ``post_score`` (0-100). Calls ``record_impact`` once a tranche is released.

Both fall back to an SPL Memo (``{"app":"threshold","kind":"progress_report"|
"impact",...}``) when the program path cannot be used, and to a local mock
row without a signer, the same way disbursements do. Each response carries
``record_type`` and ``fallback_reason``. The app enforces the program's own
order: no report or score before the first tranche, one report per released
tranche (409 otherwise). File the report after a tranche and before releasing
the next one: ``POST /fund/disburse`` files an automatic placeholder hash only
when the program still lacks a report for that step.

Devnet memo ledger (backend)
----------------------------

``backend/services/solana_service.py`` writes each contribution and each
tranche disbursement as an SPL Memo transaction. The memo holds a compact
JSON record (round, amount, kind), and the API returns the signature with a
Solana Explorer link (``?cluster=devnet``) so anyone can check the record.

- ``SOLANA_KEYPAIR``: the server signer, as a JSON array of 64 ints or a base58
  secret key. Devnet only. Without it the service uses an ephemeral key or a
  mocked signature, and the rest of the app works the same.
- ``SOLANA_RPC_URL``: defaults to ``https://api.devnet.solana.com``.
- ``GET /api/v1/admin/solana-status`` shows the signer address and balance.

Anchor program
--------------

``blockchain/programs/threshold_fund`` models the funding lifecycle on chain:

- ``initialize_round``: a funding round for a region with a target and deadline.
- ``record_contribution``: a contribution to an open round.
- ``submit_progress_report``: a progress report from the implementing partner.
- ``disburse_tranche``: release of the next tranche.
- ``record_impact``: pre- and post-intervention scores.

Build and test (Rust toolchain; Anchor CLI for deploys):

.. code-block:: bash

   cd blockchain
   cargo check
   cargo test
   anchor build              # needs the Anchor CLI
   anchor deploy --provider.cluster devnet

After a deploy, set ``SOLANA_PROGRAM_ID`` to the program id.

Node client
-----------

``blockchain/client`` holds small scripts for checking the setup.

.. code-block:: bash

   cd blockchain
   npm ci
   node client/deploy.js validate-env
   node client/interact.js health

``THRESHOLD_CHAIN_MODE=mock`` (the default) returns structured mock responses
without credentials. ``THRESHOLD_CHAIN_MODE=devnet`` connects to the RPC URL
and needs ``SOLANA_PROGRAM_ID`` and ``SOLANA_KEYPAIR_PATH``.
