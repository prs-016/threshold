Local Setup
===========

Paths below are relative to the ``threshold/`` folder.

Environment
-----------

Copy the template. Every value may stay empty: the app then shows only data
it has fetched (or "No data"), takes demo pledges and mocks Solana writes.

.. code-block:: bash

   cp .env.example .env

Docker
------

.. code-block:: bash

   docker compose up --build

- Frontend: http://localhost:3000
- Backend: http://localhost:8000 (health check at ``/health``)
- OpenAPI schema: http://localhost:8000/api/v1/openapi.json

Optional Solana client smoke test:

.. code-block:: bash

   docker compose --profile blockchain up blockchain_client

Without Docker
--------------

Backend (Python 3.11):

.. code-block:: bash

   cd backend
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn main:app --reload --port 8000

Frontend (Node 20):

.. code-block:: bash

   cd frontend
   npm ci
   VITE_API_URL=http://localhost:8000 npm run dev

Vite reads ``VITE_*`` variables from the shell or from ``frontend/.env.local``,
not from ``threshold/.env``.

Tests
-----

.. code-block:: bash

   (cd backend && python -m pytest -q)
   (cd frontend && npm test --if-present && npm run build)
   (cd blockchain && cargo test && node --test)

Snowflake helper scripts
------------------------

One-off Snowflake scripts live in ``scripts/snowflake``. They read
``threshold/.env``. ``nuke_snowflake_data.py`` only lists what it would drop
unless you pass ``--yes``.
