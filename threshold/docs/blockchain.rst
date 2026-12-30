Solana Integration
==================

THRESHOLD uses Solana devnet in two ways.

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
