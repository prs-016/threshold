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

Admin page
----------

``/admin`` (not linked in the navbar) is the operator dashboard for the admin
endpoints. ``vercel.json``, ``public/_headers`` and ``nginx.conf.template`` all
send ``X-Robots-Tag: noindex`` for it and keep the app's framing rules. Sign in
with ``ADMIN_TOKEN``; the token stays in the tab's ``sessionStorage`` and goes
to the API only as the ``X-Admin-Token`` header. If the frontend and backend
are on different origins, ``CORS_ORIGINS`` must list the frontend so the
browser may send that header.

Service worker (PWA)
--------------------

``npm run build`` also writes ``dist/sw.js`` and ``dist/sw-manifest.json``.
Both must be served from the site root with ``Cache-Control: no-cache`` so a
new build is picked up at once; ``vercel.json``, ``public/_headers`` and
``nginx.conf.template`` already do this, and serve ``manifest.webmanifest`` as
``application/manifest+json``. The worker only registers on https (or
localhost). If ``VITE_API_URL`` points at another origin, the worker also keeps
offline copies of that origin's public ``GET /api/v1/*`` responses, and the
build adds a ``preconnect`` hint for it. To clear a device's saved data, use
the browser's site settings (or DevTools > Application > Clear storage).
