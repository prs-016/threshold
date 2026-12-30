Donor voting
============

Donors help set the fund's priorities, such as which region the next matching
round goes to. A vote is signed by the donor's Solana wallet and weighted by
the devnet USDC that wallet gave through Solana Pay.

Code: ``backend/routers/voting.py`` (API), ``backend/services/voting.py``
(signed message, signature check, weights, tally),
``frontend/src/pages/VotePage.jsx`` and
``frontend/src/components/Vote/ProposalCard.jsx`` (the ``/vote`` page),
``frontend/src/utils/solanaWallet.js`` (wallet helpers).

Proposals
---------

An admin creates a proposal with ``POST /api/v1/proposals`` and the
``X-Admin-Token`` header::

    {
      "question": "Which region should the next matching round go to?",
      "description": "optional",
      "options": ["Coral Triangle", "Baltic Sea", "Arabian Sea"],
      "opens_at": "2027-01-05T00:00:00Z",
      "closes_at": "2027-01-19T00:00:00Z"
    }

- 2 to 6 options, each 1 to 120 characters and different from the others.
- ``opens_at`` defaults to now. ``closes_at`` must be after ``opens_at`` and in
  the future.
- Status follows the clock: ``upcoming`` before ``opens_at``, ``open`` until
  ``closes_at``, then ``closed``. ``POST /api/v1/proposals/{id}/close`` closes
  one now.

Tables: ``proposals``, ``proposal_options``, ``votes`` (primary key
``proposal_id, wallet``) and ``vote_nonces``.

How a vote is signed
--------------------

1. The page finds an injected wallet (``window.phantom.solana`` or
   ``window.solana`` with ``connect`` and ``signMessage``). With none it shows
   "Install Phantom and switch to devnet".
2. It asks ``GET /api/v1/votes/nonce`` for a nonce and the server's current
   time (``issued``).
3. The wallet signs this exact UTF-8 text with ``signMessage`` (lines joined by
   ``\n``, no trailing newline)::

       THRESHOLD vote
       proposal:<proposal id>
       option:<option id>
       nonce:<nonce>
       issued:<issued>

4. The page posts ``{wallet, option_id, nonce, issued, signature}`` to
   ``POST /api/v1/proposals/{id}/vote``; the signature is base58.

The page never calls ``signTransaction`` or any method that sends a
transaction. Signing costs nothing and nothing goes on chain.

What the backend checks
-----------------------

In this order, so that a bad request does not use up a valid nonce:

- the proposal exists (404) and is open (409);
- ``option_id`` belongs to it (422);
- ``issued`` parses and is no more than 6 minutes old or 1 minute in the
  future (410 or 422);
- the signature, with solders ``Signature.verify`` against the wallet's
  ``Pubkey``, over the text rebuilt from the request fields (401 if it does not
  match, 422 if the key or signature is malformed);
- with ``VOTING_REQUIRE_DONATION=1``, the wallet has a paid donation (403);
- the nonce was issued by this server (400), is unused (409) and is under 5
  minutes old (410). It is then marked used in the same transaction that
  stores the vote.

A wallet has one vote per proposal. A later signed vote replaces the earlier
one while the proposal is open (``replaced: true`` in the answer). Each stored
vote keeps its signature and signed text, so anyone can re-verify it from
``GET /api/v1/proposals/{id}/results``.

Weights
-------

A vote's weight is the sum of ``amount_usd`` over the wallet's rows in
``solana_pay_donations`` with status ``paid`` and that wallet as ``payer``.
A donation is only marked paid after the backend matched it to a confirmed
devnet USDC transfer on chain (see :doc:`blockchain`), so the weight is
verified money, not a claim. 1 devnet USDC counts as 1 USD.

- Weights are computed when results are read. While a proposal is open a new
  donation raises that wallet's weight; once it is closed only donations paid
  before ``closes_at`` count, so the result stops moving.
- Wallets with no paid donation can vote with weight 0. Each option shows
  their count separately (``zero_weight_votes``); they do not change the
  weighted shares. ``VOTING_REQUIRE_DONATION=1`` refuses them instead.
- ``share`` is an option's weighted total divided by the total weight, or
  ``null`` when no weighted vote exists yet.

Results list wallets (public keys) and weights only. No email, name or IP
address is stored with a vote.

Settings
--------

``VOTING_REQUIRE_DONATION``
    ``1`` to accept votes only from wallets with a paid Solana Pay donation.
    Default ``0``.

``VOTING_NONCE_RATE_LIMIT``
    Nonce requests per client IP per minute (default 30, ``0`` turns it off).
    Behind a proxy set ``TRUST_PROXY=1`` so the client IP is read from
    ``X-Forwarded-For``.

Devnet only: weights come from devnet Solana Pay donations, and the page tells
donors to switch their wallet to devnet. A signed message is the same on every
cluster, so the page cannot check which cluster the wallet is set to.
