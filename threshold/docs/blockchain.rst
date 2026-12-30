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
- ``set_trigger``: a parametric payout trigger on a round (v0.3, see
  :doc:`triggers`).
- ``release_on_trigger``: the oracle's release of a trigger's escrowed USDC
  tranche to the NGO wallet (v0.3).

Build and test (Rust toolchain; Anchor CLI for deploys):

.. code-block:: bash

   cd blockchain
   cargo check
   cargo test
   anchor build              # needs the Anchor CLI
   anchor deploy --provider.cluster devnet

After a deploy, set ``SOLANA_PROGRAM_ID`` to the program id.

v0.3: parametric triggers (needs a new devnet deploy)
-----------------------------------------------------

What changed in ``programs/threshold_fund`` (0.2.0 to 0.3.0):

- New account ``RoundTrigger`` (212 bytes + 8-byte discriminator) at
  ``["trigger", round_pda, [trigger_index]]``: metric id, fixed-point
  threshold, tranche amount, mint, NGO wallet, oracle authority, when it was
  set, and after release the observed value, observation date, data hash and
  release time.
- New instruction ``set_trigger`` (round authority signs, pays for the
  account). Triggers cannot be changed after they are set.
- New instruction ``release_on_trigger`` (the trigger's oracle authority
  signs). It checks the observation (``logic::check_trigger_release``) and the
  two token accounts (``logic::read_token_account``,
  ``logic::check_payout_accounts``), then CPIs SPL Token ``Transfer`` from the
  escrow (owned by the trigger PDA, signed with its seeds) to the NGO's token
  account. Only the classic SPL Token program is accepted.
- New events ``TriggerSet`` and ``TriggerReleased`` (value, date, hash, amount).
- New error codes 6026-6042, appended; 6000-6025 keep their numbers.
- Unchanged: ``FundingRound`` and ``Contribution`` layouts and sizes, the five
  existing instructions, their accounts, arguments and discriminators, and the
  existing events. Rounds already on devnet keep working and can take
  triggers. ``idl/threshold_fund.json`` gains the new items only (the old
  entries are byte-identical), and the Node client and
  ``backend/services/threshold_program.py`` gain builders for the new
  instructions.

The repo's IDL was produced with ``anchor-lang``'s ``idl-build`` feature
(``cargo test __anchor_private_print_idl --features idl-build``), assembled the
way ``anchor build`` does. ``cargo test`` covers the rules; the token CPI
itself runs only on a validator (``tests/localnet.integration.test.js`` under
``anchor test``).

Deploy steps (devnet, done by hand):

.. code-block:: bash

   cd threshold/blockchain
   anchor build
   anchor keys list                      # must match declare_id! in lib.rs and Anchor.toml
   anchor test                           # optional: localnet run, including the trigger lifecycle
   solana program show <PROGRAM_ID> --url devnet   # current size and upgrade authority
   anchor upgrade target/deploy/threshold_fund.so --program-id <PROGRAM_ID> \
     --provider.cluster devnet           # or `anchor deploy --provider.cluster devnet` for a first deploy
   npm run idl:copy                      # target/idl -> idl/threshold_fund.json; commit any diff

If the upgrade fails because the program account is too small for the larger
binary, extend it first (``solana program extend <PROGRAM_ID> <extra bytes>
--url devnet``) and run the upgrade again. The program id does not change, so
``SOLANA_PROGRAM_ID`` stays the same. Then set ``ORACLE_KEYPAIR`` on the
backend (a separate devnet key with a little SOL), store a trigger, send it
with ``POST /api/v1/admin/triggers/{round_id}/{index}/chain`` and fund the
escrow (:doc:`triggers`).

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

Solana Pay donations (devnet USDC)
----------------------------------

Donors can pay a round in devnet USDC from any wallet that supports the
`Solana Pay transfer request spec <https://docs.solanapay.com/spec>`_. The
server never holds the donor's keys; the wallet builds and signs the transfer.

``POST /api/v1/funding/rounds/{round_id}/solana-pay`` with ``{"amount_usd": 25}``
  Validated like ``/contribute`` (round active, deadline not passed, amount > 0,
  demo-mode cap) and rate limited with it (``CONTRIBUTE_RATE_LIMIT``). Stores a
  pending donation with a fresh random ``reference`` pubkey and returns::

      solana:<recipient>?amount=25&spl-token=<USDC mint>&reference=<reference>
          &label=THRESHOLD&message=Donation%20to%20...&memo=threshold%3Actb_...

  ``label``, ``message`` and ``memo`` are percent-encoded (UTF-8, like
  ``encodeURIComponent``); the amount is a plain decimal with no exponent.
  The recipient is ``SOLANA_PAY_RECIPIENT``, else the ``SOLANA_KEYPAIR`` signer.
  The in-memory key used when ``SOLANA_KEYPAIR`` is empty does not count (its
  tokens would be lost on restart), so with neither set the endpoint answers
  409 ``Solana Pay not configured``. It also answers 409 unless
  ``SOLANA_RPC_URL`` is devnet or a local validator.

``GET /api/v1/funding/solana-pay/{reference}``
  ``pending``, ``paid`` or ``expired``. While not paid, each call runs
  ``getSignaturesForAddress(reference)`` (confirmed commitment) and, for each
  successful confirmed signature, ``getTransaction`` (``jsonParsed``). A
  transaction counts only if it succeeded, includes the reference key, and the
  recipient's token balance for the USDC mint (``preTokenBalances`` /
  ``postTokenBalances``) grew by exactly the requested base units. On the
  first valid transfer the donation is marked paid with a conditional update
  (so concurrent checks credit it once, and one transaction can pay only one
  donation), ``raised_amount`` grows, the donor's signature is written to the
  ledger with ``record_type`` ``solana_pay`` and its Explorer link, and the
  contribution is recorded through the program or memo path with the payment
  signature in the memo (``payment_tx``). The transparency total counts that
  money once. ``check_error`` explains a failed check (RPC down, wrong amount).

Requests expire 30 minutes after creation. A transfer that confirms after that
is still credited when its status is checked, because the tokens did move.

``backend/services/solana_pay.py`` holds the URL builder and the transfer
checks as pure functions over RPC-shaped dicts; ``tests/test_solana_pay.py``
tests them with a ``getTransaction`` fixture and mocks the RPC for the
endpoints. The frontend draws the QR code with its own encoder
(``frontend/src/utils/qr.js``: byte mode, level M, versions 1-40), tested
module for module against reference matrices from an independent encoder.
