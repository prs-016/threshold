Automatic payouts (parametric triggers)
=======================================

A funding round can carry a trigger: "pay $2,500 of devnet USDC to this NGO
wallet if degree heating weeks reach 8 in this round's region". The money sits
in an escrow on Solana devnet before anything happens, so the NGO does not
have to wait for a new appeal once the reef crosses the level. When the
backend's stored data shows the crossing, the oracle signs one transaction and
the program moves the tranche to the NGO.

Everything here is devnet only. Payouts are devnet USDC, which has no value.

How it works
------------

1. An admin stores a trigger for a round (``PUT /api/v1/admin/triggers/...``).
   It can still be edited or removed at this point.
2. The admin sends it to the program (``POST .../chain``). This runs
   ``set_trigger``, signed by the round authority (``SOLANA_KEYPAIR``). From
   now on the trigger is fixed: the program has no instruction to change it,
   and the API answers 409 to edits.
3. Someone funds the escrow with devnet USDC (see `Funding the escrow`_).
4. After every ingestion run the oracle (``backend/services/oracle.py``)
   checks each trigger that has not paid out and stores one row per check.
5. When the reading is at or above the threshold, the oracle sends
   ``release_on_trigger`` (devnet only, ``ORACLE_KEYPAIR`` set). The program
   checks the observation and moves the tranche from the escrow to the NGO's
   USDC account in the same transaction, then marks the trigger released so it
   can never pay twice.

The round page (``/impact/{round_id}``) shows the trigger in plain words, the
latest reading against the threshold, and every check with a link to the
devnet explorer.

Metrics
-------

The program stores only a metric id; the backend maps it to a stored column.
Values are whatever the ingestion pipeline stored for the round's region (real
data only; a missing value stays missing and no check passes on it).

.. list-table::
   :header-rows: 1

   * - id
     - API name
     - ``region_features`` column
     - unit
   * - 0
     - ``dhw``
     - ``dhw_current``
     - °C-weeks (NOAA Coral Reef Watch)
   * - 1
     - ``score``
     - ``threshold_proximity_score``
     - THRESHOLD score, 0-10
   * - 2
     - ``sst_anomaly``
     - ``sst_anomaly``
     - °C
   * - 3
     - ``bleaching_alert``
     - ``bleaching_alert_level``
     - Coral Reef Watch alert level

Thresholds and observed values are sent as fixed point with two decimals
(8.25 is sent as 825), rounded half away from zero.

On chain
--------

``set_trigger(trigger_index, metric_id, threshold, tranche_amount, mint, ngo_wallet, oracle_authority)``
  Round authority only. Creates the ``RoundTrigger`` account at
  ``["trigger", round_pda, [trigger_index]]`` (``trigger_index`` 0-3, so up to
  four triggers per round). ``tranche_amount`` is in the mint's base units
  (USDC: 6 decimals). The trigger PDA owns the escrow, which is its associated
  token account for ``mint``.

``release_on_trigger(observed_value, observation_date, data_hash)``
  Signed by the trigger's ``oracle_authority``. Accounts: the round, the
  trigger, the oracle, the escrow token account, the NGO's token account and
  the SPL Token program. It fails unless all of these hold
  (``programs/threshold_fund/src/logic.rs``, with unit tests):

  - the tranche has not been released before (``TriggerAlreadyReleased``);
  - ``observation_date`` is not in the future (``ObservationInFuture``) and not
    before the UTC day the trigger was set (``ObservationBeforeTrigger``), so a
    trigger never pays for a reading taken before it existed;
  - ``observed_value >= threshold`` (``BelowThreshold``);
  - the escrow is an initialized token account in the trigger's mint owned by
    the trigger PDA, and the destination is one in the same mint owned by the
    NGO wallet (``Escrow*Mismatch`` / ``Destination*Mismatch`` /
    ``InvalidTokenAccount``);
  - the escrow holds at least the tranche (``InsufficientEscrow``).

  Then it transfers the tranche with the trigger PDA as signer, stores the
  observation (value, date, hash, time) on the trigger, and emits
  ``TriggerReleased`` with the value, date and hash.

The data hash
-------------

``data_hash`` is the SHA-256 of the reading the oracle used, as canonical JSON
(sorted keys, no spaces)::

    {"date":"2026-12-28","metric":"dhw","region_id":"great_barrier_reef","source":"noaa_crw:...","value":6.2}

Anyone can rebuild it from ``GET /api/v1/triggers/checks`` (or the open-data
export) and compare it with the ``TriggerReleased`` event, so the release
points at one stored row.

The oracle
----------

``run_oracle`` runs at the end of every ingestion run (after the rescore and
the alert check) and from ``POST /api/v1/admin/triggers/check``. For each
trigger not yet released it reads the newest non-null value of its metric for
the round's region and records a check with one of these decisions:

=====================  ==========================================================
 ``no_data``            no stored reading for that metric and region
 ``before_trigger``     the newest reading is dated before the trigger was set
 ``below_threshold``    under the threshold
 ``would_release``      crossed, not sent; ``reason`` lists every blocker
 ``released``           ``release_on_trigger`` sent; ``tx_signature`` is set
 ``already_released``   the chain says this tranche already went out
 ``failed``             the transaction could not be built or sent
=====================  ==========================================================

A release is sent only when all of these are true, otherwise the check is
``would_release`` with the reasons: the program id is set
(``program_not_configured``), ``SOLANA_RPC_URL``'s host is a devnet host, using
the same hostname rule as the rest of the backend but without the local
validator allowance (``cluster_not_devnet``), ``ORACLE_KEYPAIR`` is set
(``oracle_keypair_not_set``) and is the trigger's oracle authority
(``oracle_keypair_does_not_match_trigger``), the trigger was sent on chain
(``trigger_not_on_chain``), its account exists (``trigger_account_missing_on_chain``)
and the escrow holds the tranche (``escrow_underfunded``). The release
transaction first creates the NGO's USDC account if it does not exist yet
(paid by the oracle), then calls ``release_on_trigger``.

API
---

Public:

- ``GET /api/v1/triggers``: every trigger with its latest reading.
- ``GET /api/v1/triggers/rounds/{round_id}``: a round's triggers, latest
  readings, chain addresses (trigger PDA, escrow) and check history.
- ``GET /api/v1/triggers/checks?round_id=&limit=``: checks, newest first.

Admin (``X-Admin-Token``):

- ``PUT /api/v1/admin/triggers/{round_id}/{trigger_index}`` with
  ``{"metric": "dhw", "threshold": 8, "tranche_usdc": 2500, "ngo_wallet": "<pubkey>",
  "ngo_name": "...", "oracle_authority": "<pubkey or empty>"}``. An empty
  ``oracle_authority`` means the ``ORACLE_KEYPAIR`` pubkey. The mint is
  ``SOLANA_USDC_MINT`` (devnet USDC by default).
- ``DELETE /api/v1/admin/triggers/{round_id}/{trigger_index}``: only before it
  is on chain.
- ``POST /api/v1/admin/triggers/{round_id}/{trigger_index}/chain``: sends
  ``set_trigger``. Needs ``SOLANA_PROGRAM_ID``, a devnet ``SOLANA_RPC_URL``,
  ``SOLANA_KEYPAIR`` and a round already opened with
  ``POST /api/v1/admin/chain/init-round/{round_id}``. Idempotent.
- ``POST /api/v1/admin/triggers/check``: run the oracle now.

Funding the escrow
------------------

The escrow is the trigger PDA's associated token account for the mint (the
``escrow`` field of ``GET /api/v1/triggers/rounds/{round_id}``). With the Node
client, from a wallet that holds devnet USDC:

.. code-block:: bash

   cd blockchain
   THRESHOLD_CHAIN_MODE=devnet SOLANA_PROGRAM_ID=<id> SOLANA_KEYPAIR_PATH=<funder.json> \
     node client/interact.js fund-escrow <round PDA> 0 2500000000

That creates the escrow account if needed and moves 2,500 USDC (base units)
into it. Devnet USDC comes from Circle's testnet faucet.
``get-trigger`` prints the trigger account, and ``release-trigger`` sends a
release by hand with a given value, date and hash.

Settings
--------

- ``ORACLE_KEYPAIR``: the oracle signer (JSON array of 64 ints or base58).
  Empty: nothing is ever sent; crossings are recorded as ``would_release``.
  It needs a little devnet SOL for fees and for creating NGO token accounts.
- ``SOLANA_RPC_URL``, ``SOLANA_PROGRAM_ID``, ``SOLANA_KEYPAIR``,
  ``SOLANA_AUTHORITY_PUBKEY`` and ``SOLANA_USDC_MINT`` as in :doc:`blockchain`.
