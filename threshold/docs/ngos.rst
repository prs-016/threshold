NGO portal
==========

Charities working in THRESHOLD's regions can sign up, get verified and see
what reached them. A verified NGO gets a public profile in the directory and
its Solana wallet becomes a payout wallet for funding rounds in its regions
(devnet only).

Code: ``backend/routers/ngos.py`` (API), ``backend/services/ngos.py`` (EIN
check, signed messages, session tokens, donations), ``backend/ingest/propublica.py``
(the ProPublica client the ingestion pipeline also uses), and on the frontend
``frontend/src/pages/NgoDirectoryPage.jsx`` (``/ngos``),
``NgoProfilePage.jsx`` (``/ngos/:id``), ``NgoRegisterPage.jsx``
(``/ngo/register``), ``NgoDashboardPage.jsx`` (``/ngo``),
``frontend/src/components/Admin/NgoPanel.jsx`` (the section on ``/admin``) and
``frontend/src/utils/ngo.js``.

What is stored
--------------

Only public organisation details: legal name, EIN, website, regions,
description, wallet, and what ProPublica returns for the EIN (IRS name, city,
state, NTEE code when given, IRS subsection). The one exception is the
optional contact email, which is only for the THRESHOLD team: it is returned
to the NGO's own dashboard and to admins, never by a public endpoint. Nothing
else about a person is asked for or kept. Table: ``ngos``.

Signing up
----------

1. The page asks ``GET /api/v1/ngos/nonce`` for a single-use nonce (5 minutes)
   and the server time (``issued``). Nonces are the donor-voting ones
   (``vote_nonces`` table, see :doc:`voting`).
2. The NGO's wallet signs this exact UTF-8 text with ``signMessage`` (lines
   joined by ``\n``, no trailing newline; the EIN as ``NN-NNNNNNN``)::

       THRESHOLD NGO registration
       ein:<EIN>
       wallet:<wallet public key>
       nonce:<nonce>
       issued:<issued>

3. The page posts ``POST /api/v1/ngos/register``::

       {
         "legal_name": "...", "ein": "12-3456789", "website": "https://...",
         "regions": ["coral_triangle"], "contact_email": null, "description": null,
         "wallet": "<base58>", "nonce": "...", "issued": "...", "signature": "<base58>"
       }

The server checks, in order: the fields (website http(s), 1 to 8 known
regions, email shape); the signed ``issued`` time; the ed25519 signature with
solders (``services/voting.py``, the same check votes use); that no verified
or revoked NGO already has this EIN and no application already uses this
wallet; then the EIN on
ProPublica's Nonprofit Explorer. An unknown EIN, or an IRS name that does not
match the legal name (the registry's word test), is refused with 422 and the
nonce is kept. If ProPublica cannot be reached the application is stored with
``ein_check = "unavailable"`` and an admin re-checks it later. Only then is the
nonce used and the application stored as ``pending``.

The signature and the signed text are kept and shown on the public profile, so
anyone can re-check that the NGO controls its wallet. Because the first line
differs, a vote signature can never be accepted as a registration or a
sign-in, and the other way round.

Statuses
--------

======== ==========================================================
pending  New application. Editable by the NGO. Not public.
verified ProPublica matched the EIN **and** an admin approved it.
         Public profile; the wallet is a payout wallet.
rejected An admin turned the application down. The EIN and wallet
         can apply again.
revoked  An admin withdrew a verified NGO. Not public, not a payout
         wallet, and the EIN and wallet cannot apply again.
======== ==========================================================

Admin endpoints (``X-Admin-Token``), also on the ``/admin`` page under
"NGO applications":

- ``GET /api/v1/admin/ngos`` (optional ``?status=``)
- ``POST /api/v1/admin/ngos/{id}/recheck``: run the ProPublica check again
  (pending only)
- ``POST /api/v1/admin/ngos/{id}/approve``: pending to verified; 409 unless
  ``ein_check`` is ``matched``
- ``POST /api/v1/admin/ngos/{id}/reject`` and ``.../revoke``: optional
  ``{"reason": "..."}``, shown to the NGO on its dashboard

Directory
---------

``GET /api/v1/ngos`` (optional ``?region_id=``) and ``GET /api/v1/ngos/{id}``
return verified NGOs only; anything else answers 404. They never include the
contact email or the review status.

Payout wallets
--------------

Wherever the backend reads ``CHARITY_WALLETS`` (today: opening a round on the
Solana program, ``POST /api/v1/admin/chain/init-round/{round_id}``), it also
takes the wallets of verified NGOs that work in the round's region. Order:
``CHARITY_WALLETS`` first, then NGOs by approval time, at most 8 (the
program's limit). The response's ``charity_wallet_source`` says ``env``,
``env+ngo``, ``ngo`` or ``signer_demo``. ``CHARITY_WALLETS`` keeps working as
before.

A funding round can also name a verified NGO's EIN as its ``partner_ein``
(``POST /api/v1/fund/rounds``); the round then shows the NGO as partner.

Dashboard
---------

Sign-in: the NGO signs::

    THRESHOLD NGO sign-in
    wallet:<wallet public key>
    nonce:<nonce>
    issued:<issued>

and posts ``{wallet, nonce, issued, signature}`` to ``POST /api/v1/ngos/session``.
The answer holds a session token: ``v1.<base64url claims>.<base64url
HMAC-SHA256>``, with the NGO id, wallet and expiry, keyed by
``NGO_SESSION_SECRET``. It lasts ``NGO_SESSION_TTL_MINUTES`` (30 by default).
The page keeps it in ``sessionStorage`` only (never ``localStorage``, a cookie
or a URL) and sends it as ``Authorization: Bearer <token>``. Every session
request checks that the NGO still uses that wallet. Session responses are sent
with ``Cache-Control: no-store``, and the service worker never caches a
request with an ``Authorization`` header.

- ``GET /api/v1/ngos/me``: the NGO, with status, EIN check and contact email.
- ``PATCH /api/v1/ngos/me``: change ``description``, ``website`` and
  ``regions`` (pending or verified NGOs only).
- ``GET /api/v1/ngos/me/dashboard``: donations received, totals overall and by
  region, the NGO's regions with their current risk score, alert level and
  funding gap, and active alerts (regions at ``watch``, ``high`` or
  ``critical``, plus threshold crossings logged by the alert evaluator in the
  last 30 days).
- ``GET /api/v1/ngos/me/donations.csv``: the same donations as CSV (date, kind,
  amount, round, region, record type, receipt id and URL, record and payment
  transactions). Text cells that start with ``=``, ``+``, ``-`` or ``@`` are
  prefixed with ``'`` so spreadsheets never run them.

Donations received come from THRESHOLD's own ledger, never from an estimate:

- contributions to funding rounds whose ``partner_ein`` is the NGO's EIN
  (``solana_transactions`` tranche 0), one entry per contribution id: a Solana
  Pay donation (its devnet USDC transfer plus THRESHOLD's record) shows once,
  as ``solana_pay``; other contributions show as ``round_contribution``;
- paid Solana Pay donations whose recipient is the NGO's wallet.

Each entry links to its receipt page (``/receipt/<contribution id>``, see
:doc:`receipts`). Everything is devnet: no real money moves.

Settings
--------

``NGO_SESSION_SECRET``
    HMAC key for session tokens. Set a long random value in production. Empty:
    a random key is made when the process starts, so sessions end on restart
    and are not shared between instances.
``NGO_SESSION_TTL_MINUTES``
    Session lifetime in minutes (default 30).
``NGO_NONCE_RATE_LIMIT``
    ``GET /api/v1/ngos/nonce`` requests per client IP per minute (default 30,
    0 disables).
``NGO_REGISTER_RATE_LIMIT``
    ``POST /api/v1/ngos/register`` requests per client IP per hour (default 5,
    0 disables).

Limits
------

- US charities only: the check needs an EIN that ProPublica's Nonprofit
  Explorer knows. ProPublica's API has not been checked live from this
  workspace (see ``backend/ingest/propublica.py``).
- The IRS subsection is shown to admins (501(c)(3) yes or no) but does not
  block approval.
- Rate limits and the per-process session key are per instance, like the other
  limits in ``backend/rate_limit.py``.
