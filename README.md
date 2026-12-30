# THRESHOLD

[![CI](https://github.com/prs-016/threshold/actions/workflows/ci.yml/badge.svg)](https://github.com/prs-016/threshold/actions/workflows/ci.yml)
![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20Vite-646CFF?style=flat-square)
![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square)
![Chain](https://img.shields.io/badge/Solana-devnet-14F195?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

> Every climate crisis has a point of no return. THRESHOLD tries to find it before it's crossed.

**Live demo:** TBD

## What it is

Climate aid tends to follow news coverage. By the time a crisis is on camera,
the ecological threshold has usually been crossed and recovery costs far more
than prevention would have.

THRESHOLD scores eight ocean regions (Great Barrier Reef, California Current,
Arabian Sea and others) on how close they are to a tipping point and turns that
into a **Days to Threshold** countdown. It then puts the risk next to the aid
funding actually committed, so the gap is visible, and lets people fund
prevention rounds whose contributions and tranche releases are recorded on
Solana.

Main views:

- **Globe**: every region coloured by risk, with tsunami history and biological overlays.
- **Triage queue**: regions ranked by days to threshold.
- **Region brief**: score breakdown, stress signals (sea surface temperature,
  dissolved oxygen, degree heating weeks, chlorophyll and more), news coverage
  and the funding gap.
- **Funding gap and counterfactuals**: committed funding against risk, and
  prevention cost against past recovery cost.
- **Fund**: open funding rounds, contributions and a public ledger with
  Solana Explorer links.
- **Compare** (`/compare?regions=a,b,c`): two to four regions side by side
  (score, alert level, data coverage, data date, days to threshold, funding
  gap and latest readings), an overlaid score / SST anomaly / DHW chart in
  colour-blind-safe colours, and a table view.
- **Embeddable widget** (`/embed/<region>`): a small score card NGOs can put on
  their own site with an `<iframe>`; the region brief's **Embed** button gives
  the snippet. See [threshold/docs/embed.rst](threshold/docs/embed.rst).

## Solana integration

THRESHOLD records its funding flow on Solana devnet.

1. **Anchor program** (`threshold/blockchain/programs/threshold_fund`). It
   models the funding lifecycle on chain: `initialize_round`,
   `record_contribution`, `submit_progress_report`, `disburse_tranche` and
   `record_impact`, with deadlines, in-order tranche releases (40/30/30) and a
   progress report required before each later tranche. When
   `SOLANA_PROGRAM_ID` is set, the backend opens rounds on chain
   (`POST /api/v1/admin/chain/init-round/{round_id}`) and records each
   contribution and disbursement as a program call.
2. **Memo fallback.** Without a deployed program, or when the program refuses a
   step, the backend writes the record as an SPL Memo holding a small JSON
   record. With no signer key at all, records are kept locally and marked as
   mock, and the rest of the app works the same.

Every record carries a `record_type` (`program`, `memo` or `mock`) and, when
it is on chain, a devnet Explorer link. The **Ledger** page
(`/ledger`, backed by `GET /api/v1/fund/ledger`) lists them. No donor email or
personal data goes on chain.

### Solana Pay donations (devnet USDC)

The donate modal has a **Pay with Solana (devnet USDC)** option. The backend
creates a [Solana Pay](https://docs.solanapay.com/spec) transfer request
(`POST /api/v1/funding/rounds/{round_id}/solana-pay`) with a fresh `reference`
key, and the modal shows it as a QR code plus an "Open in wallet" link. The
donor's wallet (Phantom, Solflare, set to devnet) signs the USDC transfer
itself. The modal polls `GET /api/v1/funding/solana-pay/{reference}` every 3 s;
the backend finds the transfer by its reference, checks that the recipient's
devnet USDC balance grew by exactly the requested amount, then adds it to the
round once, writes the donor's signature to the ledger (`record_type`
`solana_pay`) and records the contribution through the program or memo path as
above. Requests expire after 30 minutes.

Devnet test tokens only: the endpoints refuse to run unless `SOLANA_RPC_URL`
is devnet or a local validator. Set `SOLANA_PAY_RECIPIENT` to a devnet wallet
you control (otherwise the `SOLANA_KEYPAIR` signer receives the tokens; with
neither set, Solana Pay answers 409). Devnet USDC comes from Circle's faucet
(mint `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU`); 1 devnet USDC is counted
as 1 USD.

**Impact page** (`/impact`, `/impact/:roundId`). For each funding round it
shows raised against target, the three-step tranche timeline with Explorer
links, progress report hashes and before/after impact scores, read from the
round's account on the program (`GET /api/v1/impact/rounds`, cached 60 s). A
round gets the "Verified on Solana devnet" badge only when its values came from
chain; otherwise it shows the app's database records with a note. Impact
scores stay empty ("Not reported yet") until `record_impact` is called.
Admins file reports and scores with
`POST /api/v1/impact/rounds/{round_id}/progress-report` and `/impact`.
`SOLANA_AUTHORITY_PUBKEY` lets a backend without the signer key still read
rounds from chain.

Details: [threshold/docs/blockchain.rst](threshold/docs/blockchain.rst).

### Donation receipts

After a demo pledge, a Stripe test payment or a Solana Pay donation, the donate
modal offers **View receipt**: a shareable page at `/receipt/<id>` (the id is
the contribution id, or any of the record's or payment's signatures). It shows
the round, region, amount, time, record type and Explorer links, and checks the
record against devnet: `GET /api/v1/receipts/{id}` fetches the transaction
(`getTransaction`, jsonParsed, cached 10 minutes) and confirms that the memo or
program call carries the same round, amount and contribution id
(`verification.verified` is `true`/`false` with a reason; `null` with "not on
chain" for local records). `GET /api/v1/receipts/{id}/badge.svg` is an
embeddable badge ("Donated $X to <region> · verified on Solana devnet", or
"· recorded"); the page has the copyable embed code, a copy-link button and
X/LinkedIn share links (intent URLs only; the app posts nothing). Receipts never
contain the donor's email or its hash. A card payment's receipt appears once
Stripe's webhook has recorded it. Details:
[threshold/docs/receipts.rst](threshold/docs/receipts.rst).

## Architecture

```text
Browser ── React + Vite (Vercel)
   │  HTTPS (VITE_API_URL)
   ▼
FastAPI backend (Docker on Render)
   ├── SQLite, seeded on startup   (or Snowflake, optional)
   ├── ML layer: threshold/ml/models + ml/saved_models
   ├── Gemini, GDELT, ElevenLabs   (optional, with fallbacks)
   └── Solana devnet: SPL Memo ledger + threshold_fund Anchor program
```

| Folder | What's in it |
|---|---|
| `threshold/frontend` | React 18, Vite, Tailwind CSS, globe.gl, D3 |
| `threshold/backend` | FastAPI app, SQLAlchemy models, routers, services |
| `threshold/ml` | Tipping-point classifier, days-to-threshold forecaster, counterfactual cost model, ThresholdNet (LSTM + attention) and training code |
| `threshold/blockchain` | Anchor program and Node client scripts |
| `threshold/docs` | Sphinx docs: architecture, setup, deploy, API, Solana |
| `threshold/scripts/snowflake` | One-off Snowflake helper scripts |

## Data

Every number in the app comes from a public source, and anything no source
measures is shown as "No data" rather than made up:

- **NOAA Coral Reef Watch** virtual stations: sea surface temperature, SST
  anomaly, HotSpot, Degree Heating Weeks and bleaching alert level.
- **NOAA GML Mauna Loa** daily CO2 (global background).
- **Open-Meteo Marine**: raw sea surface temperature where no reef station exists.
- **GDELT**: news volume, tone and headlines per region (tone is a labelled proxy).
- **ProPublica Nonprofit Explorer**: every charity's EIN is verified before it is shown.
- **NOAA CoastWatch ERDDAP**: satellite chlorophyll-a per region, with an anomaly
  against the same month in other years.
- **CalCOFI** bottle data (ERDDAP): dissolved oxygen and nitrate for the
  California Current, per cruise. Sparse readings are stored on their own date
  and used in the score for up to 120 days (`OCEAN_SPARSE_WINDOW_DAYS`).

With `INGEST_ON_STARTUP=true` the backend fetches these when its data is empty
or older than 48 hours. `POST /api/v1/admin/ingest` runs it on demand, and
`python scripts/check_sources.py` checks each source's format. The **Sources**
page (`/sources`) shows each source's status and last update. Funding totals
start at $0. Payments are demo pledges unless Stripe test keys are set, and
Solana writes are mocked unless a devnet signer is set.

## Run locally

### With Docker

```bash
cd threshold
cp .env.example .env        # optional; all values may stay empty
docker compose up --build
```

- Frontend: http://localhost:3000
- Backend: http://localhost:8000 (health at `/health`, API docs at `/docs`)

### Without Docker

Backend (Python 3.11):

```bash
cd threshold/backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Frontend (Node 20), in a second terminal:

```bash
cd threshold/frontend
npm ci
VITE_API_URL=http://localhost:8000 npm run dev
```

Anchor program (Rust toolchain; the Anchor CLI only for deploys):

```bash
cd threshold/blockchain
cargo test
```

## Environment variables

The full list, with comments, is in
[`threshold/.env.example`](threshold/.env.example). The main ones:

| Variable | Used by | Purpose |
|---|---|---|
| `CORS_ORIGINS` | backend | Comma-separated frontend origins allowed to call the API |
| `ADMIN_TOKEN` | backend | Required in the `X-Admin-Token` header for admin and fund-management writes. Empty = those endpoints are closed |
| `GEMINI_API_KEY` | backend | News summaries, risk enrichment, charity discovery |
| `STRIPE_SECRET_KEY` / `VITE_STRIPE_PUBLISHABLE_KEY` | backend / frontend | Stripe test mode. Empty = demo pledges |
| `SOLANA_KEYPAIR` | backend | Devnet signer (JSON byte array or base58). Empty = mocked writes |
| `SOLANA_PROGRAM_ID` | backend, client | Anchor program id after deploy |
| `SOLANA_PAY_RECIPIENT` | backend | Devnet wallet that receives Solana Pay USDC donations. Empty = the `SOLANA_KEYPAIR` signer; neither = Solana Pay off |
| `SOLANA_AUTHORITY_PUBKEY` | backend | Impact page: authority whose round accounts are read. Empty = the `SOLANA_KEYPAIR` signer |
| `DATABASE_URL` | backend | Defaults to SQLite in `threshold/backend` |
| `SNOWFLAKE_*` | backend, scripts | Optional Snowflake warehouse |
| `VITE_API_URL` | frontend | Backend URL, baked in at build time |
| `INGEST_BACKTEST_HISTORY` | backend | `1` also stores each Coral Reef Watch station's full daily history (back to 1985) for the Backtest page. Default off |
| `NGO_SESSION_SECRET` | backend | HMAC key for NGO dashboard session tokens. Empty = a random key per process (sessions end on restart) |

| `ORACLE_KEYPAIR` | backend | Devnet signer that releases automatic payouts. Empty = crossings are only recorded as "would release" |

Never commit a real `.env`. `VITE_*` values end up in the browser, so they must
never hold secrets.

## Deploy

The app is set up for free tiers: the backend on Render and the frontend on
Vercel. Check each provider's current free-plan terms when you sign up.

### Backend on Render

[`render.yaml`](render.yaml) is a Render Blueprint for a free Docker web
service built from `threshold/backend/Dockerfile`, with `/health` as its
health check.

1. Push this repository to GitHub.
2. In Render, choose **New > Blueprint** and select the repository.
3. Fill in the prompted values. They can all stay empty for a demo, but set
   `ADMIN_TOKEN` to a long random string
   (`python -c "import secrets; print(secrets.token_urlsafe(32))"`).
4. Once deployed, open `https://<your-service>.onrender.com/health`.

Free services sleep when idle (the first request after a pause is slow), and
the disk isn't persistent, so the SQLite demo data is re-seeded on each start.

### Frontend on Vercel

1. In Vercel, choose **Add New > Project** and import the repository.
2. Set **Root Directory** to `threshold/frontend`. The framework preset is Vite.
3. Add the environment variable `VITE_API_URL` = your Render URL, with no
   trailing slash. Optionally add `VITE_STRIPE_PUBLISHABLE_KEY`.
4. Deploy, then put the Vercel URL in `CORS_ORIGINS` on Render and redeploy the
   backend.

More detail: [threshold/docs/deploy.rst](threshold/docs/deploy.rst).

## Installable app (PWA)

The frontend is an installable web app with a hand-written service worker (no
extra packages). Chrome, Edge and Android offer **Install**; on iPhone use
**Share > Add to Home Screen**.

- **What works offline.** Pages you opened while online load from saved data.
  Public `GET /api/v1/*` JSON is fetched network first, and a copy is saved on
  the device. When the network or the API is down, the saved copy is shown and
  a banner says `Offline: showing data from <time>` (or `Live data
  unavailable: ...` when only the API is down). Nothing is made up: data you
  never loaded shows the usual error or "No data".
- **What is never saved.** POSTs and other writes, `/admin`, `/alerts`,
  `/solana-pay`, Stripe/payment routes, any URL with a token, key or signature
  in it, and any request with an `Authorization` or `X-Admin-Token` header.
  The rules are in `threshold/frontend/src/sw/routing.js`.
- **Updates.** Each build gets a new worker version (a hash of the output),
  so old caches are dropped. A new version waits until you press **Reload** on
  the "Update available" notice.
- **When it registers.** Production builds only, on https or localhost, never
  inside the `/embed/` widget.
- **Build output.** `npm run build` writes `dist/sw.js` and
  `dist/sw-manifest.json` (the precache list) via
  `threshold/frontend/tools/pwaPlugin.js`. The 1.8 MB globe chunk is not
  precached; it is saved the first time the War Room loads. Icons are drawn by
  `node tools/generate-icons.mjs` (Node built-ins only) into `public/icons/`.
- **Testing locally.** `npm run build && npx vite preview`, then open
  `http://localhost:4173`. In DevTools > Application you can see the worker,
  the caches and the manifest, and tick **Offline** to try it.

The same pass added a skip-to-content link, visible focus outlines, labels on
icon-only buttons, a mobile menu, a keyboard list of the globe's regions
(Tab on the War Room page), reduced motion support and contrast fixes for text
below WCAG AA on the dark theme.

## Tests

```bash
cd threshold/backend && pip install -r requirements-dev.txt && python -m pytest -q
cd threshold/frontend && npm test --if-present && npm run build
cd threshold/blockchain && cargo test && node --test
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs
the backend tests, the frontend build, `cargo check` and `cargo test` for the
Anchor program, the Node client tests, and a Docker build of the backend with
a `/health` smoke test.

## Alerts

Anyone can ask to be told when a region crosses into the critical window: the
"Get alerts" button on a region brief (that region) or on the triage queue (any
region). The alert fires when a region's threshold proximity score goes from
below the chosen threshold (default 7.0) to at or above it between two
ingestion runs. Null scores never trigger an alert, and the first run only sets
the baseline.

- **Webhook**: an `https://` URL on a public host. Private, loopback and
  link-local addresses (and names that resolve to them) are refused, and the
  check runs again before every POST. Each POST carries
  `X-Threshold-Timestamp` and `X-Threshold-Signature: sha256=<hex>`, where the
  hex is HMAC-SHA256(`ALERTS_WEBHOOK_SECRET`, `"<timestamp>.<raw body>"`).
- **Email**: double opt-in. Only offered when `SMTP_HOST` and
  `ALERTS_FROM_EMAIL` are set; otherwise sign-up answers 409.
- Nothing is sent unless `ALERTS_SEND_ENABLED=1`. Until then, matching
  crossings are logged as "would send". A subscription gets at most one alert
  per 24 hours, and every alert has an unsubscribe link that deletes it.
- `GET /api/v1/alerts` (admin) lists subscriptions with masked targets and the
  recent alert events.

Env vars: `ALERTS_SEND_ENABLED`, `ALERTS_WEBHOOK_SECRET`, `ALERTS_APP_URL`,
`ALERTS_PUBLIC_API_URL`, `ALERTS_SUBSCRIBE_RATE_LIMIT`, `ALERTS_COOLDOWN_HOURS`,
`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERTS_FROM_EMAIL`.
On Render's free plan the disk isn't persistent, so subscriptions stored in
SQLite are lost on restart; use a persistent `DATABASE_URL` to keep them. More:
[threshold/docs/alerts.rst](threshold/docs/alerts.rst).

## Donor voting

Donors vote on priorities, such as which region the next matching round goes
to, on the **Vote** page (`/vote`). An admin opens a proposal (a question with
2 to 6 options and open/close times) with `POST /api/v1/proposals` and the
`X-Admin-Token` header. To vote, the page connects an injected Solana wallet
(Phantom or another Phantom-compatible provider) and asks it to sign this text
with `signMessage`:

```
THRESHOLD vote
proposal:<proposal id>
option:<option id>
nonce:<server nonce>
issued:<ISO time>
```

The wallet signs a message only. Nothing goes on chain, no fee is paid, and the
page never calls `signTransaction`. The backend gets a single-use nonce from
`GET /api/v1/votes/nonce` (valid 5 minutes), rebuilds the text and checks the
ed25519 signature with solders before it accepts
`POST /api/v1/proposals/{id}/vote`. Each wallet has one vote per proposal; a
later signed vote replaces the earlier one while the proposal is open.

A vote's weight is the total of that wallet's paid Solana Pay donations
(devnet USDC, each confirmed on chain; see above), counting donations paid
before the proposal closes. Wallets with no donation can vote with weight 0;
results show them separately. `VOTING_REQUIRE_DONATION=1` refuses them instead.
`GET /api/v1/proposals/{id}/results` lists every vote's wallet, weight and
signature, so anyone can re-check the tally. No email or name is collected.

Env vars: `VOTING_REQUIRE_DONATION`, `VOTING_NONCE_RATE_LIMIT`. More:
[threshold/docs/voting.rst](threshold/docs/voting.rst).

## Matching pools

A sponsor pledges to match Solana Pay donations to a region or a funding round:
a ratio (1:1, 2:1, ...), a cap in USD, and start and end times. An admin creates
the pool with `POST /api/v1/matching/pools` and the `X-Admin-Token` header,
giving the sponsor's name and Solana wallet (and the NGO's wallet). Each paid,
confirmed Solana Pay donation in scope is matched first come, first served until
the cap is used up; the last one that fits gets a partial match. Every match is
stored per donation and, when `SOLANA_KEYPAIR` is set, written as a devnet memo
with the pool id, the donor's transfer signature and the matched amount.
Without a signer it is stored as not on chain, like the rest of the ledger.

A match is a pledge, not a transfer, so it never changes a round's raised
amount. The sponsor pays it by sending devnet USDC to the NGO; an admin posts
that transaction's signature to `POST /api/v1/matching/pools/{id}/settle`, and
the backend checks on devnet that the NGO's USDC balance grew by at least the
amount owed and the sponsor's fell before it marks the matches paid.

Pages: `/matching` lists pools and `/matching/:poolId` shows one with every
match and the settlement. Fund round cards, region pages and impact round pages
show live progress (matched so far, cap, time left). The donate modal says
"Your $10 becomes $20 with <sponsor>'s match" when a pool applies, and receipts
show the match. Matches are in the open-data export at
`/api/v1/export/matching.csv` and `.json`. No new env vars. More:
[threshold/docs/matching.rst](threshold/docs/matching.rst).

## Backtest

The **Backtest** page (`/backtest`) asks how much warning THRESHOLD's score
would have given before past coral bleaching events. For each event in
[`threshold/data/backtest_events.json`](threshold/data/backtest_events.json)
(Great Barrier Reef 2016, 2017, 2020, 2022 and 2024; Southeast Asia 2010; each
dated to the month the named agency reported it), the backend recomputes the
daily score from NOAA Coral Reef Watch station history and reports the first
day in the 180 days before onset that the score reached 5 (watch) and 7
(critical), the lead time in days, the peak Degree Heating Weeks, and the daily
series for a chart. Missing days stay missing and are counted.

Station history is not stored by default, to keep startup light. Fill it once
with `POST /api/v1/admin/ingest?backtest=true` (header `X-Admin-Token`), or
`cd threshold/backend && python -m ingest --backtest`, or set
`INGEST_BACKTEST_HISTORY=1` so every ingestion run keeps it. It goes into its
own `region_history` table, so the live `region_features` table stays small.
Until then the page shows "Run the backtest ingest". Endpoints:
`GET /api/v1/backtest/cases` and `GET /api/v1/backtest/cases/{case_id}`.

The backtest score uses the inputs that have daily history back to those
years (SST anomaly, DHW and Bleaching Alert Area, about 68% of the thermal
score's weight); each case reports that coverage. Event onsets have month
precision, so lead times are approximate to within a few weeks.

## Admin dashboard

`/admin` is an operator page for the admin endpoints that already exist. It is
not linked from the navbar, and every host config marks it
`X-Robots-Tag: noindex` (the page also adds a robots meta tag).

- **Sign in** with the server's `ADMIN_TOKEN`. The page checks it with
  `GET /api/v1/admin/whoami` (answers `{"ok": true}`, or the same 403 as any
  admin write) and only then keeps it, in `sessionStorage` for this tab. It is
  sent as the `X-Admin-Token` header, never in a URL, a cookie or a log, and is
  removed on **Sign out**, when the tab closes, or when the server answers 403.
  The token gives write access, so use it only on a device you trust.
- **Panels**: data ingestion (run in the background or wait, plus each data
  source's status and last error); rescore (background or wait); funding rounds
  (create a round, disburse the next unreleased tranche, open a round on the
  Solana program, file a progress report, record before/after impact scores);
  alerts (masked subscriptions, activate a stored webhook); Solana status
  (signer, devnet balance, ledger mode, program id). There is no backtest
  endpoint, so the page offers none.
- Every write opens an in-page confirm dialog that names the action and its
  target. The answer is shown after it runs: status, `record_type`, a Solana
  Explorer link (devnet, only for `explorer.solana.com` URLs) and any
  `fallback_reason`. Missing values read "No data".

With `ADMIN_TOKEN` unset every admin endpoint answers 403, so the page can't
sign in. No new environment variables.

## Open data and feeds

Region status changes and every stored measurement are public and readable
from any site (CORS `*`, GET only), for NGOs, newsrooms and researchers. The
Sources page has a "Data & feeds" section, and each region brief has
"Download data".

- `GET /api/v1/feeds/status.json` (JSON Feed 1.1) and
  `GET /api/v1/feeds/status.rss` (RSS 2.0): one item per region per day when
  the measured daily score changes alert level or moves by 0.5 or more against
  the previous scored day. Days without a score are skipped; no data means an
  empty feed. `?region=<id>`, `?limit=` (max 500).
- `GET /api/v1/export/regions/{id}.csv` / `.json`: every `region_features`
  column for the region, with `?from=` / `?to=` (YYYY-MM-DD). An empty cell or
  `null` means not measured. `/meta.json` lists each column, its unit and
  source, and a licence note per provider ("see provider terms" where unsure).
- `GET /api/v1/export/all.zip`: every region's CSV plus `manifest.json`,
  streamed, uncompressed size capped by `EXPORT_ZIP_MAX_MB` (default 50).

Env vars: `PUBLIC_APP_URL` (frontend URL for item links; empty = no links),
`EXPORT_ZIP_MAX_MB`. More: [threshold/docs/open-data.rst](threshold/docs/open-data.rst).

## Data verification

Every ingestion run fingerprints what it stored, so anyone can check that a
reading was not edited after it was fetched. For each source and region, the
run's readings are written in a canonical form (sorted keys, six decimals,
half-even), hashed with SHA-256 into a Merkle tree (0x00 leaf / 0x01 node
prefixes), and the roots are combined into one run root (0x02 run leaves).
With a devnet signer (`SOLANA_KEYPAIR`) the run root is written to Solana
devnet in an SPL Memo; without one it is stored as not on chain.

- `GET /api/v1/attestations`, `/attestations/runs`, `/attestations/runs/{id}`:
  roots, row counts, fetch URLs and devnet links.
- `GET /api/v1/attestations/proof?source=&region=&date=`: leaf, proof path and
  roots for a stored reading; `POST /api/v1/attestations/verify` checks one.
- `GET /api/v1/regions/{id}/score` names the attestation run behind the score
  (`data_attestation`).
- The Sources page has a "Verify" section that checks a proof in your browser,
  and `python threshold/scripts/verify_data.py --api <backend URL> --current`
  redoes everything from the public API and the devnet memo (standard library
  only).

Env var: `ATTESTATION_KEEP_LEAF_RUNS` (proof rows kept for the newest N runs,
default 10). More: [threshold/docs/verification.rst](threshold/docs/verification.rst).

## Weekly region briefs

Each week every region gets a short brief (about 120 to 180 words) built only
from stored data: the daily score and its change over the ISO week, Degree
Heating Weeks, SST anomaly, CO2, chlorophyll, the funding gap, open rounds,
contributions recorded that week and the GDELT headlines stored for the
region. The region page shows it with numbered, clickable sources, and
`/brief` ("This week") shows all regions.

- With `GEMINI_API_KEY`, Gemini gets only those facts, each with an id, and
  must cite ids. Sentences that cite an id that was not given, or hold a number
  that is not in the facts, are dropped. If too little is left, or the call
  fails, the brief comes from a fixed template. Without a key the template is
  always used. Each brief says which (`method`, `note`).
- Stored in `region_briefs`, one row per region and week; a stored week is only
  rewritten with `force=true`.
- `POST /api/v1/admin/briefs/generate?week=2026-W52&force=false` (admin token;
  default week: the last complete one). `.github/workflows/weekly-briefs.yml`
  calls it every Monday (needs the `ADMIN_TOKEN` secret and a
  `THRESHOLD_API_URL` variable).
- `GET /api/v1/briefs/latest`, `/api/v1/briefs/regions/{id}/latest`,
  `/api/v1/briefs/regions/{id}` (past weeks). The status feeds list briefs too
  (`?briefs=false` to leave them out).
- Opt-in weekly email for email alert subscribers: off unless
  `BRIEFS_EMAIL_ENABLED=1` and email alerts are configured.

Env vars: `BRIEFS_NEWS_LIMIT` (default 5), `BRIEFS_EMAIL_ENABLED` (default 0).
More: [threshold/docs/briefs.rst](threshold/docs/briefs.rst).

## NGO portal

Charities working in THRESHOLD's regions can apply, get verified and follow
what reached them.

- **Sign up** (`/ngo/register`): legal name, US EIN, website, regions, an
  optional contact email and a Solana wallet. The backend looks the EIN up on
  ProPublica's Nonprofit Explorer (the same client the ingestion pipeline uses)
  and stores what it returns: IRS name, city, state and NTEE code. An unknown
  EIN or an IRS name that does not match is refused. The NGO proves it owns the
  wallet by signing a single-use server nonce with `signMessage` (same nonce
  and ed25519 check as donor voting; nothing goes on chain).
- **Review**: applications start `pending`. An admin approves them on `/admin`
  ("NGO applications") only when the EIN matched; they can also be rejected,
  and verified NGOs revoked.
- **Directory** (`/ngos`, `/ngos/:id`): verified NGOs only, with their regions,
  IRS facts, payout wallet and the signed wallet proof. The contact email is
  never shown publicly.
- **Payout wallets**: opening a round on the Solana program now takes
  `CHARITY_WALLETS` plus the wallets of verified NGOs working in the round's
  region (max 8). `CHARITY_WALLETS` works as before.
- **Dashboard** (`/ngo`): the NGO signs a nonce with its wallet and gets a
  short-lived HMAC session token, kept in `sessionStorage` only. It shows
  donations received (Solana Pay and round contributions to rounds that name
  its EIN as partner, each linking to its receipt), totals by region, its
  regions' current risk score, alert level and funding gap, active alerts, a
  profile form (description, website, regions) and a CSV download.

Only public organisation details are stored, plus the optional contact email.
Env vars: `NGO_SESSION_SECRET`, `NGO_SESSION_TTL_MINUTES`,
`NGO_NONCE_RATE_LIMIT`, `NGO_REGISTER_RATE_LIMIT`. More:
[threshold/docs/ngos.rst](threshold/docs/ngos.rst).

## Automatic payouts (parametric triggers)

A funding round can carry a trigger such as "pay $2,500 of devnet USDC to
this NGO's wallet if degree heating weeks reach 8". The tranche waits in an
escrow on Solana devnet, owned by the trigger's account on the
`threshold_fund` program. After every ingestion run the backend's oracle reads
the latest stored value of the trigger's metric for the round's region (DHW,
THRESHOLD score, SST anomaly or bleaching alert level; real ingested data
only) and records a check. When the value is at or above the threshold it
signs `release_on_trigger` with the value, its date and a SHA-256 of the
reading; the program checks the value, that the tranche was never paid and
that the escrow holds enough, then moves the USDC to the NGO in the same
transaction.

- Sending happens only when `SOLANA_RPC_URL` is a devnet host and
  `ORACLE_KEYPAIR` is set. Otherwise each crossing is stored as
  "would release" with the reason.
- Admin: `PUT /api/v1/admin/triggers/{round_id}/{index}` stores a trigger,
  `POST .../chain` sends `set_trigger` (after which it cannot change),
  `POST /api/v1/admin/triggers/check` runs the oracle now.
- Public: `GET /api/v1/triggers`, `GET /api/v1/triggers/rounds/{round_id}` and
  `GET /api/v1/triggers/checks`. The round page (`/impact/{round_id}`) shows
  the trigger, the latest reading against the threshold and every check with a
  devnet Explorer link.
- The program change needs a new devnet deploy; the steps are in
  [threshold/docs/blockchain.rst](threshold/docs/blockchain.rst).

More: [threshold/docs/triggers.rst](threshold/docs/triggers.rst).

## The map

The Home page globe shows everything THRESHOLD stores that has a place: region
scores (with alert level and 30-day trend), the NOAA Coral Reef Watch stations
behind them (each with its latest Degree Heating Weeks and alert level),
open funding rounds, active alerts, the latest paid donations (amount and time
only, never a wallet or email), ocean readings (SST, chlorophyll-a, oxygen,
nitrate, each with its own date) and the past bleaching events from
[`threshold/data/backtest_events.json`](threshold/data/backtest_events.json).
Verified NGOs and matching pools appear as soon as those features' tables or
services exist; until then the panel lists them as "Not installed yet".

- A **Map layers** panel switches each layer on and off and has a legend. Its
  item lists are the keyboard and screen reader route to every point.
- Clicking a point (or a list entry) opens a details panel with the item's
  source and date and links to its region, funding round, receipt or source.
- When the backtest's `region_history` is stored, a **score history** slider
  shows each region's stored score on any day.
- Missing values read "No data". If the API is down the panel says so and the
  globe still starts.

Endpoints: `GET /api/v1/map/layers` (one GeoJSON-like payload; every feature
has `source` and `date`; cached `MAP_LAYERS_CACHE_SECONDS`, default 60) and
`GET /api/v1/map/history?date=YYYY-MM-DD`. Each CRW ingestion also keeps the
newest reading and polygon centre of every station in `crw_station_latest`.
More: [threshold/docs/map.rst](threshold/docs/map.rst).

## Credits

- **Prakhar Shah**: project lead and maintainer.
- **Contributors** (original DataHacks 2026 hackathon team): Divyansh Kanodia,
  Jake Wanderer and Rocio Saez.

Built with support from the Solana Microgrant (MLH).

Notes from the hackathon build are kept in
[`threshold/docs/history`](threshold/docs/history).

## License

MIT. See [LICENSE](LICENSE).
