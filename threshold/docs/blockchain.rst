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
