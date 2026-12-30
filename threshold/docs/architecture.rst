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
