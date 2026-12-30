Donation receipts
=================

Every contribution gets a public receipt page that anyone can check against
Solana devnet, and a small badge a donor can put on their own site.

Where receipts come from
------------------------

A receipt is built from THRESHOLD's ledger row for a contribution
(``solana_transactions``, tranche 0). After a successful donation the donate
modal shows **View receipt**, which opens ``/receipt/<contribution id>``:

- demo pledge: the record exists straight away;
- Stripe test payment: the record is written when Stripe's
  ``payment_intent.succeeded`` webhook arrives, so the page may say "No receipt
  with this id yet" for a moment (it has a **Try again** button);
- Solana Pay: the record is written when the transfer is confirmed.

The receipt id can be the contribution id (``ctb_...``), the record's own
transaction signature (program, memo or local ``mock_...`` hash), or the
donor's Solana Pay transfer signature, which resolves to the record that
points at it. Disbursement records are not receipts. Ids must match
``[A-Za-z0-9_-]{1,128}``; anything else, or an unknown id, is a 404.

Endpoints
---------

``GET /api/v1/receipts/{id}``

.. code-block:: json

   {
     "receipt_id": "ctb_0123456789abcdef",
     "contribution_id": "ctb_0123456789abcdef",
     "round_id": "round_great_barrier_reef",
     "round_title": "...",
     "region_id": "great_barrier_reef",
     "region_name": "Great Barrier Reef",
     "amount_usd": 12.5,
     "timestamp": "2026-12-29T18:00:00+00:00",
     "record_type": "memo",
     "on_chain": true,
     "tx_hash": "<record signature>",
     "explorer_url": "https://explorer.solana.com/tx/<sig>?cluster=devnet",
     "payment_tx": "<Solana Pay transfer signature or null>",
     "payment_explorer_url": "...",
     "verification": {"verified": true, "reason": "...", "network": "Solana devnet", "cached": false}
   }

``GET /api/v1/receipts/{id}/badge.svg`` returns an ``image/svg+xml`` badge,
``Cache-Control: public, max-age=600``. Its text is fixed apart from the
amount and the region name, which is XML-escaped and cut to 40 characters:

- "Donated $X to <region> · verified on Solana devnet" (green)
- "Donated $X to <region> · recorded" (grey: not on chain, or not checked)
- "Donated $X to <region> · not verified" (amber: the chain disagrees)

Verification
------------

``verification.verified`` is:

- ``null`` with reason ``"not on chain"`` for local (``mock``) records;
- ``null`` when no check could run: ``SOLANA_RPC_URL`` is not devnet or a
  local validator (mainnet is never queried), the Solana SDK is missing, the
  RPC failed, or the node does not have the transaction yet;
- ``true`` or ``false`` otherwise, with a reason naming what matched or which
  field differed.

The server fetches the record's transaction with ``getTransaction``
(``jsonParsed``, confirmed commitment) and checks that it did not fail and
that:

- **memo records**: an SPL Memo with THRESHOLD's JSON body names a
  ``contribution`` for the same round, amount (to the cent) and contribution
  id, and THRESHOLD's ledger signer signed the transaction;
- **program records**: a ``record_contribution`` call to ``SOLANA_PROGRAM_ID``
  carries the same contribution id (u64), amount in cents and donor hash,
  against this round's PDA and the same authority. With ``SOLANA_PROGRAM_ID``
  unset the result is ``null``;
- **Solana Pay transfer with no record row** (should not happen, but is
  handled): the devnet USDC transfer matches the donation request's
  recipient, mint, amount and reference.

Found transactions are cached in memory for 10 minutes, "not found" answers
for 30 seconds; RPC errors are not cached. ``verification.cached`` says
whether the answer came from the cache.

Sponsor matches
---------------

When a matching pool matched the donation (see :doc:`matching`), the receipt's
``matches`` list gives each sponsor, ratio, matched amount, whether the match
is still ``pledged`` or ``paid`` (the sponsor's settlement was checked on
devnet), and the match's memo record with its Explorer link when on chain. The
receipt page shows them under **Sponsor match**. The list is empty otherwise.

Privacy
-------

Receipts never include the donor's email or its hash: the receipt queries do
not read ``stripe_transactions`` at all, and a test asserts that neither the
email nor its SHA-256 appears in the JSON or the badge.

Receipt page
------------

``/receipt/:id`` (no nav link) shows the receipt, the verification status in
plain words, Explorer links for the record and the Solana Pay payment, a
**Copy link** button, **Share on X** and **Share on LinkedIn** intent links
(they open a draft in the donor's own browser; the app posts nothing), and the
badge with copyable embed code::

   <a href="https://YOUR-FRONTEND-HOST/receipt/ctb_..." target="_blank" rel="noopener">
     <img src="https://YOUR-API-HOST/api/v1/receipts/ctb_.../badge.svg"
          alt="THRESHOLD donation receipt: Great Barrier Reef" height="22"></a>

The page may only be framed by the app itself (``public/_headers`` lists
``/receipt/*`` with ``frame-ancestors 'self'``).
