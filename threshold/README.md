# THRESHOLD application code

This folder holds the app itself. The main documentation, including setup,
environment variables, deployment and credits, is in the
[repository README](../README.md).

| Path | Contents |
|---|---|
| `backend/` | FastAPI API (Dockerfile builds from this folder: `docker build -f backend/Dockerfile .`) |
| `frontend/` | React + Vite app |
| `ml/` | Models, saved weights and training code |
| `blockchain/` | Solana Anchor program and Node client scripts |
| `docs/` | Sphinx docs (`pip install -r docs/requirements.txt && python -m sphinx -b html docs docs/_build`) |
| `scripts/snowflake/` | One-off Snowflake helper scripts |
| `docker-compose.yml` | Local stack: `cp .env.example .env && docker compose up --build` |
| `.env.example` | Every environment variable the code reads, all optional |

See [docs/index.rst](docs/index.rst) for the docs table of contents.
