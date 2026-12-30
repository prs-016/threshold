Architecture
============

.. code-block:: text

   Browser (React + Vite, Vercel)
        |  HTTPS, VITE_API_URL
        v
   FastAPI backend (Docker, Render)
        |-- SQLite (seeded on startup)  or  Snowflake (optional)
        |-- ML layer: ml/models + ml/saved_models
        |-- Gemini, ReliefWeb, GDELT, ElevenLabs (optional, with fallbacks)
        '-- Solana devnet: SPL Memo ledger + threshold_fund Anchor program

Frontend
--------

- React 18 + Vite, Tailwind CSS, globe.gl and D3.
- Pages: globe ("war room"), triage queue, region briefs, funding gap,
  fund flows and a guided tour.
- Reads the backend URL from ``VITE_API_URL`` at build time.

Backend
-------

- FastAPI app in ``backend/main.py`` with routers in ``backend/routers``.
- SQLAlchemy models in ``backend/models``. SQLite by default; the database is
  created and seeded on startup when it's empty, so a fresh container serves
  real-looking data. Snowflake is optional (``SNOWFLAKE_*`` variables).
- Admin and fund-management writes need the ``X-Admin-Token`` header, which
  must match ``ADMIN_TOKEN``. With no token set, those endpoints are closed.
- Every external service is optional. With no keys set the app runs in demo
  mode: canned AI text, mocked or ephemeral Solana writes, demo pledges.

Machine learning
----------------

- ``ml/models``: tipping-point classifier, days-to-threshold forecaster,
  counterfactual cost estimator and ``ThresholdNet`` (LSTM + attention).
- ``ml/saved_models``: trained weights and the classifier JSON.
- ``torch`` is optional. Without it the backend uses the lighter models, which
  keeps the image small enough for a free host.

Blockchain
----------

- The backend writes each contribution and disbursement to Solana devnet as an
  SPL Memo, so every record has an explorer link.
- ``blockchain/programs/threshold_fund`` is an Anchor program that models
  funding rounds, contributions, progress reports, tranche releases and impact
  records. See :doc:`blockchain`.

Ocean chemistry data
--------------------

- ``backend/ingest/chlorophyll.py`` reads satellite chlorophyll-a from a NOAA
  CoastWatch ERDDAP griddap dataset (``ERDDAP_BASE_URL``,
  ``ERDDAP_CHL_DATASET``) in a small box around each region's sea point,
  averages each composite and computes the anomaly against the region's own
  mean for the same calendar month in other years (at least three).
- ``backend/ingest/calcofi.py`` reads CalCOFI bottle data (ERDDAP tabledap,
  ``CALCOFI_DATASET``) for the California Current: dissolved oxygen (ml/L) and
  nitrate (µmol/L) in the 0-50 m band, averaged per cruise, with a nitrate
  anomaly against the same quarter in other years.
- Both are stored on their measurement date only. Scoring uses the most
  recent value no older than ``OCEAN_SPARSE_WINDOW_DAYS`` (120) and names its
  date. Dataset ids and variable names need a live check with
  ``scripts/check_sources.py``.
