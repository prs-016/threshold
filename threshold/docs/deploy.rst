Deployment
==========

The project runs on free tiers: the backend on Render (Docker web service) and
the frontend on Vercel (static Vite build). Nothing here uses AWS.

Backend on Render
-----------------

``render.yaml`` at the repository root is a Render Blueprint for the backend.

1. Push the repository to GitHub.
2. In Render: **New > Blueprint**, pick the repository, and apply.
3. Fill in the prompted variables. All may stay empty for a demo, but set
   ``ADMIN_TOKEN`` to a long random string and ``CORS_ORIGINS`` to your Vercel
   URL once you have it.
4. Wait for the deploy, then open ``https://<service>.onrender.com/health``.

Free-plan services sleep when idle, so the first request after a pause is
slow, and the disk isn't persistent, so the SQLite demo data is re-seeded on
each start.

Frontend on Vercel
------------------

1. In Vercel: **Add New > Project**, import the repository.
2. Set **Root Directory** to ``threshold/frontend``. The framework preset is Vite.
3. Add ``VITE_API_URL`` = your Render URL (no trailing slash), and optionally
   ``VITE_STRIPE_PUBLISHABLE_KEY``.
4. Deploy, then add the Vercel URL to ``CORS_ORIGINS`` on Render.

``frontend/vercel.json`` rewrites every path to ``index.html`` so a refresh on
a client-side route doesn't 404.
