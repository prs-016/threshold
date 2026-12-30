Open data: feeds and exports
============================

NGOs, newsrooms and researchers can follow region status changes in a feed
reader and download every stored measurement. These endpoints are public,
read-only, cacheable for five minutes and readable from any origin. Nothing is
invented: with no measured data the feeds are empty and the CSVs hold only a
header.

On the site: the Sources page has a **Data & feeds** section with the feed
links and the export-all zip, and every region brief has **Download data**
(CSV or JSON).

Status feeds
------------

- ``GET /api/v1/feeds/status.json``: `JSON Feed 1.1 <https://www.jsonfeed.org/version/1.1/>`_,
  served as ``application/feed+json``.
- ``GET /api/v1/feeds/status.rss``: RSS 2.0, served as
  ``application/rss+xml; charset=utf-8``, with an ``atom:link rel="self"``.

Query parameters: ``region=<id>`` (one region; unknown ids answer 404) and
``limit`` (1 to 500, default 100). Items are newest first.

What makes an item
~~~~~~~~~~~~~~~~~~

The feeds read the daily score stored in ``region_features.threshold_proximity_score``.
For each region, days are taken in date order and each scored day is compared
with the region's previous scored day. A day becomes an item when either:

- its alert level differs (``normal`` below 3.5, ``watch`` from 3.5,
  ``high`` from 5.0, ``critical`` from 7.0, the same cut-offs as the region
  alert level), or
- the score moved by 0.5 or more, up or down.

Days with no score (no regional input measured) are skipped; they are never
treated as a change. A region's first scored day has nothing to compare with,
so it is not an item. There is at most one item per region per day.

Note that the region page's headline score is a 30-day mean of these daily
scores, so a feed item can appear on a day the headline level does not change.

Each item has a stable id, ``threshold-region-status:<region_id>:<date>`` (the
RSS ``guid``, with ``isPermaLink="false"``), a title, a plain-text description
with both scores, both dates and the day's data coverage, and a publication
time of 00:00 UTC on the data date. JSON Feed items also carry the numbers in
a ``_threshold`` extension object.

Links: set ``PUBLIC_APP_URL`` (the frontend's public URL, for example
``https://threshold.vercel.app``) and each item links to
``<PUBLIC_APP_URL>/region/<id>``. When it is unset, items have no link, and the
RSS channel link (which RSS requires) is the API's own base URL.

``lastBuildDate`` is the last data refresh time when one is recorded, else the
newest item's date, and is left out of an empty feed.

The frontend's ``index.html`` has no ``<link rel="alternate">`` for the feeds:
the documented deploy serves the API from another origin (``VITE_API_URL``), so
a relative link would point at the static host. Feed readers can use the URLs
on the Sources page.

Region exports
--------------

- ``GET /api/v1/export/regions/{region_id}.csv``
- ``GET /api/v1/export/regions/{region_id}.json``
- ``GET /api/v1/export/regions/{region_id}/meta.json``

Optional filters: ``from=YYYY-MM-DD`` and ``to=YYYY-MM-DD``, both inclusive.
A malformed date, or ``from`` after ``to``, answers 422.

The CSV is plain RFC 4180 with a header row: ``region_id``, ``date``, then every
other ``region_features`` column in table order (measurements, the score
``threshold_proximity_score``, ``data_coverage``, ``source`` and ``fetched_at``).
An empty cell means the value was not measured. Nothing is filled in,
interpolated or carried forward. The response's ``Link: <…/meta.json>;
rel="describedby"`` header points at the column notes.

The JSON export has ``meta`` (as ``meta.json``), ``columns`` and ``rows``, with
``null`` for values not measured.

``meta.json`` lists each column with its unit, source and a description, the
sources that wrote the exported rows, and for each data source its provider,
URL, the columns it feeds and a licence note. The notes only state what is well
known, and otherwise say "see provider terms":

- NOAA Coral Reef Watch, NOAA GML CO₂, NOAA CoastWatch: NOAA data is public
  domain (US government work); see the provider for citation guidance.
- Open-Meteo: offered under CC BY 4.0 (attribution required).
- GDELT: GDELT terms apply (free use with a citation of and link to the GDELT
  Project).
- CalCOFI: see provider terms.

Check each provider's own terms before republishing.

Everything at once
------------------

``GET /api/v1/export/all.zip`` streams ``regions/<id>.csv`` for every region
(same columns as above) and then ``manifest.json``: columns, sources, licence
notes, and per file the row count and first and last dates.

The uncompressed CSV size is capped by ``EXPORT_ZIP_MAX_MB`` (default 50). Past
the cap the current file ends at a whole row, the remaining regions are
skipped, and the manifest says so (``truncated``, ``skipped_regions`` and each
file's ``truncated``).

Matching pools
--------------

``GET /api/v1/export/matching.csv`` has one row per sponsor match on a paid
Solana Pay donation, with the pool's terms (sponsor, sponsor wallet, region or
round, ratio, cap, status), the donation and match amounts, the donor's
transfer signature, the match record and the settlement signature.
``GET /api/v1/export/matching.json`` adds every pool with its progress. Donor
wallets are not included. See :doc:`matching`.

CORS
----

``backend/public_cors.py`` opens exactly these paths (plus the widget's
``/regions/{id}/summary``) to any origin, for ``GET`` and ``HEAD`` only, without
credentials. The feeds and exports also expose ``Content-Disposition`` and
``Link`` to scripts. Every other route keeps the ``CORS_ORIGINS`` allow-list.

Environment variables
---------------------

- ``PUBLIC_APP_URL``: frontend URL for item links (empty: no links). Must be an
  ``http(s)`` URL; anything else is ignored.
- ``EXPORT_ZIP_MAX_MB``: cap on the zip's uncompressed CSV size (default 50).
