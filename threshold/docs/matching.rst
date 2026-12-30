Matching pools
==============

A sponsor pledges to match donations to one region, or to one funding round:
for example 1:1 up to $5,000 between two dates. Each Solana Pay donation
(devnet USDC, see :doc:`blockchain`) that is paid and confirmed on chain inside
the pool's scope and time window is matched first come, first served until the
cap is used up. The sponsor later pays the pledge to the NGO in devnet USDC,
and that transfer is checked on devnet before the matches are marked paid.

Code: ``backend/services/matching.py`` (matching, memos, settlement check),
``backend/routers/matching.py`` (API), the call in ``_settle`` of
``backend/routers/solana_pay.py``, ``frontend/src/pages/MatchingPage.jsx``
(``/matching``), ``frontend/src/pages/MatchingPoolPage.jsx``
(``/matching/:poolId``), ``frontend/src/components/Matching/`` and
``frontend/src/utils/matching.js``.

Creating a pool
---------------

An admin creates a pool with ``POST /api/v1/matching/pools`` and the
``X-Admin-Token`` header::

    {
      "sponsor_name": "Example Sponsor",
      "sponsor_wallet": "<the sponsor's Solana wallet, base58>",
      "ngo_wallet": "<the NGO wallet that will receive the settlement>",
      "round_id": "round_great_barrier_reef",
      "ratio": "1:1",
      "cap_usd": 5000,
      "starts_at": "2027-01-05T00:00:00Z",
      "ends_at": "2027-01-19T00:00:00Z",
      "note": "optional, up to 500 characters"
    }

- Exactly one of ``region_id`` or ``round_id``. A region pool applies to every
  round in that region; a round pool to that round only.
- ``ratio``: a number or ``"N:1"`` (``2``, ``"2:1"``, ``"1:2"`` for 50 cents per
  dollar), above 0 and at most 10:1.
- ``cap_usd``: above 0, at most 10,000,000.
- ``starts_at`` defaults to now. ``ends_at`` must be after ``starts_at`` and in
  the future.
- ``sponsor_wallet`` and ``ngo_wallet`` must be valid Solana public keys and
  must differ. ``ngo_wallet`` may be left out and given at settlement instead.

A pool whose ``starts_at`` is in the past also matches donations already paid
in its window, oldest first, when it is created.

Phases
------

A pool's stored ``status`` is ``open``, ``closed`` or ``settled``. The
``phase`` shown on pages follows the clock and the cap:

- ``upcoming`` before ``starts_at``;
- ``active`` while matching;
- ``cap_reached`` when matches use the whole cap;
- ``ended`` after ``ends_at``;
- ``closed`` after ``POST /api/v1/matching/pools/{id}/close`` (admin);
- ``settled`` once the settlement transfer was checked.

How a donation is matched
-------------------------

When ``GET /api/v1/funding/solana-pay/{reference}`` confirms a transfer and
credits the round (see :doc:`blockchain`), it then calls
``matching.match_donation``. For every pool that applies to the donation's
round (its own pool or its region's), that is not settled, and whose window
holds the donation's ``paid_at`` time:

1. match = donation x ratio, rounded to the cent, cut to what is left of the
   cap (the cut rounds down, so a pool never goes over its cap);
2. the match is inserted by one SQL statement that checks the cap again, so two
   donations confirmed at the same moment cannot both take the last dollars;
3. the match is written as an SPL Memo on devnet when ``SOLANA_KEYPAIR`` is set
   (the same signer and memo code as the contribution ledger)::

       {"app":"threshold","donation_tx":"<donor's transfer signature>",
        "kind":"match_pledge","matched_usd":10.0,"pool_id":"pool_...","v":1}

   Without a signer it is stored with a ``mock_`` hash and
   ``record_type: "mock"`` (not on chain). If the memo fails it is stored the
   same way with status ``mock_rpc_failed``.

Several pools can apply to one donation; each matches it separately. A
matching error is logged and never undoes the donation. Matches are only made
for Solana Pay donations: card payments and demo pledges have no confirmed
on-chain transfer to point to.

A match is the sponsor's pledge, not a transfer. It never changes the round's
``raised_amount``, which counts donor money that actually arrived. Pages and
the API show matched, pledged (not yet paid) and paid totals separately.

``POST /api/v1/matching/pools/{id}/sync`` (admin) matches any paid donation in
scope that the pool has not matched yet, oldest first. Closing a pool does the
same first, so donations paid before the close still count.

Settling a pool
---------------

The sponsor sends devnet USDC (``SOLANA_USDC_MINT``) from ``sponsor_wallet`` to
``ngo_wallet``, for at least the pool's unpaid matches. An admin then posts
the transaction signature::

    POST /api/v1/matching/pools/{id}/settle
    {"signature": "<base58 signature>", "ngo_wallet": "<only if the pool has none>"}

The pool must be closed, ended or at its cap (409 otherwise). The backend loads
the transaction with ``getTransaction`` (jsonParsed, confirmed) on devnet and
checks that:

- it is the transaction asked for and it succeeded;
- the NGO wallet's token balance for the devnet USDC mint grew by at least the
  amount owed (more is accepted and recorded);
- the sponsor wallet's balance for that mint fell.

A failed check answers 422 with a reason (``not_found``, ``transaction_failed``,
``wrong_mint``, ``ngo_not_credited``, ``sponsor_not_debited``,
``amount_short``); an RPC error answers 502. One signature can settle one pool
only. On success the pool becomes ``settled``, every match is marked ``paid``,
and a ``match_settled`` memo (pool id, settlement signature, amount, number of
matches) is written the same way as the pledge memos. Settlement is checked on
devnet or a local validator only, never mainnet.

API
---

- ``GET /api/v1/matching/pools``: every pool with ``matched_usd``,
  ``remaining_usd``, ``progress``, ``seconds_left``, ``phase`` and totals.
  ``?round_id=`` lists the pools that apply to a round (its own and its
  region's); ``?region_id=`` lists a region's pools and the pools of its rounds.
- ``GET /api/v1/matching/pools/{id}``: one pool, every match (donation and
  match amounts, donor transfer and match record signatures with Explorer links,
  contribution id for the receipt) and the settlement.
- ``GET /api/v1/matching/quote?round_id=&amount_usd=``: what active pools would
  add to a donation made now. An estimate: the match is made when the payment
  confirms.
- ``POST /api/v1/matching/pools`` (**admin**), ``POST .../close`` (**admin**),
  ``POST .../sync`` (**admin**), ``POST .../settle`` (**admin**).
- ``GET /api/v1/receipts/{id}`` includes ``matches`` (sponsor, ratio, amount,
  pledged or paid, match record) when the donation was matched.
- ``GET /api/v1/export/matching.csv`` and ``GET /api/v1/export/matching.json``:
  every match with its pool's terms, readable from any origin (see
  :doc:`open-data`). Donor wallets are not included.

Tables: ``matching_pools`` and ``matching_matches`` (primary key ``pool_id,
donation_reference``). No new environment variables: memos use
``SOLANA_KEYPAIR`` and ``SOLANA_RPC_URL``, settlement checks use
``SOLANA_USDC_MINT``, and admin routes use ``ADMIN_TOKEN``.

Pages
-----

- ``/matching`` lists pools (live by default, or ended and settled, or all)
  with matched so far, the cap and time left, plus total matched and paid.
- ``/matching/:poolId`` shows one pool's terms, wallets, every match with links
  to the donor's receipt, and the settlement transfer.
- Fund page round cards, the region page's funding section and the impact
  round page show live pools for that round or region.
- The donate modal says "Your $10 becomes $20 with <sponsor>'s match." when an
  active pool applies; with the card or pledge method it says the match needs
  Solana Pay.
- The receipt page shows each match and whether the sponsor has paid it.

Example with curl
-----------------

::

    curl -X POST "$API/api/v1/matching/pools" -H "X-Admin-Token: $ADMIN_TOKEN" \
      -H "Content-Type: application/json" \
      -d '{"sponsor_name":"Example Sponsor","sponsor_wallet":"<pubkey>","ngo_wallet":"<pubkey>",
           "region_id":"great_barrier_reef","ratio":"1:1","cap_usd":500,"ends_at":"2027-02-01T00:00:00Z"}'

    curl -X POST "$API/api/v1/matching/pools/pool_.../close" -H "X-Admin-Token: $ADMIN_TOKEN"

    # after the sponsor's devnet USDC transfer to the NGO:
    curl -X POST "$API/api/v1/matching/pools/pool_.../settle" -H "X-Admin-Token: $ADMIN_TOKEN" \
      -H "Content-Type: application/json" -d '{"signature":"<transfer signature>"}'
