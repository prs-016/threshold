Embeddable widget
=================

NGOs and partners can show a region's live THRESHOLD score on their own site.
The widget is a small card with the region name, threshold score, alert level,
data coverage, the date of the latest data, and a "View on Threshold" link that
opens the full region brief in a new tab. Values that are not measured yet show
as "No data".

Get the snippet
---------------

Open a region brief and press **Embed**. Pick the light or dark theme and copy
the code. It looks like this (replace the host with your deployed frontend):

.. code-block:: html

   <iframe src="https://YOUR-FRONTEND-HOST/embed/great_barrier_reef"
           width="360" height="230"
           title="THRESHOLD: Great Barrier Reef ecosystem stress"
           loading="lazy" style="border:0;max-width:100%;"></iframe>

Add ``?theme=dark`` to the ``src`` for the dark card. The region id is the one
in the brief's address (``/region/<id>``).

How it works
------------

- ``/embed/<region_id>`` is a frontend route that renders without the navbar,
  banner, tour or globe, in its own small code-split chunk.
- It reads only ``GET /api/v1/regions/{region_id}/summary``, which is public,
  read-only, cacheable for five minutes and allowed from any origin. All other
  API routes keep the ``CORS_ORIGINS`` allow-list.

Framing headers
---------------

Only ``/embed/*`` may be framed by other sites; every other page may only be
framed by THRESHOLD itself (clickjacking protection).

- **Vercel** (``frontend/vercel.json``): ``/embed/(.*)`` gets
  ``Content-Security-Policy: frame-ancestors *``; every other path gets
  ``frame-ancestors 'self'`` and ``X-Frame-Options: SAMEORIGIN``.
- **nginx** (``frontend/nginx.conf.template``, used by the frontend Docker
  image): the same split, with a ``location /embed/`` block.
- **Netlify / Cloudflare Pages** (``frontend/public/_headers``):
  ``X-Frame-Options: SAMEORIGIN`` on every path, ``frame-ancestors *`` on
  ``/embed/*`` and ``frame-ancestors 'self'`` on the app's own routes. Browsers
  that support CSP ignore ``X-Frame-Options`` when ``frame-ancestors`` is set,
  so the widget stays embeddable. Add new top-level routes to that file.
- **Render static site**: the commented frontend block in ``render.yaml`` has
  the equivalent ``headers`` entries.

After deploying, check with ``curl -sI https://YOUR-FRONTEND-HOST/embed/great_barrier_reef``
and ``curl -sI https://YOUR-FRONTEND-HOST/`` that each path gets the expected headers.
