The map: everything on the globe
================================

The Home page globe is where all of THRESHOLD shows up at once: region scores,
the NOAA Coral Reef Watch stations behind them, open funding rounds, active
alerts, recent paid donations, ocean readings and past bleaching events, plus
verified NGOs and matching pools once those features are installed.

Everything comes from tables and files THRESHOLD already stores. Nothing is
invented: a value that is not stored is ``null`` in the API and reads
"No data" on the page.

Endpoint
--------

``GET /api/v1/map/layers`` returns one GeoJSON-like document::

    {
      "type": "ThresholdMapLayers",
      "generated_at": "<ISO 8601 UTC>",
      "cache_seconds": 60,
      "nulls": "null means the value is not stored; ...",
      "layers": [
        {"id": "regions", "title": "Regions", "description": "...",
         "optional": false, "source": "...", "as_of": "<newest item date or null>",
         "type": "FeatureCollection", "count": <items>, "unplaced": <items with no position>,
         "features": [...], "error": null},
        ...
      ],
      "skipped": [{"id": "verified_ngos", "title": "Verified NGOs", "reason": "..."}],
      "history": {"available": <bool>, "start": "<YYYY-MM-DD or null>", "end": "<YYYY-MM-DD or null>",
                  "days": <scored days>, "source": "region_history: ..."}
    }

Each feature is a GeoJSON ``Feature`` with a ``Point`` geometry
(``[longitude, latitude]``), or ``geometry: null`` when the stored data gives
no position (``unplaced`` counts these). Every feature's ``properties`` carry
``kind``, ``source``, ``source_url`` (or null) and ``date``; items placed at a
region's centre say so in ``position_basis``.

The payload is cached in memory for ``MAP_LAYERS_CACHE_SECONDS`` (default 60;
0 turns the cache off) and sent with ``Cache-Control: public, max-age=<same>``.
A layer that fails to build comes back empty with an ``error`` note; the
request itself does not fail.

Layers
~~~~~~

``regions``
    Each region's centre with its THRESHOLD score, alert level, data coverage,
    days to threshold and data date (``regions`` table). ``trend`` is the mean
    of the last 30 scored days minus the mean of the 30 before
    (``rising``/``falling``/``flat`` with a 0.15 band, the same rule as the
    region's trend summary), or null with fewer than 60 scored days.

``crw_stations``
    The Coral Reef Watch virtual stations each region uses. On every CRW
    ingestion the ``crw_station_latest`` table keeps each station's newest day
    with its own Degree Heating Weeks, Bleaching Alert Area level and SST
    anomaly, plus the station name and polygon centre read from the station
    file's header (``Name:``, ``Polygon Middle Latitude/Longitude:``). When a
    file gives no centre (or the rows came from a snapshot CSV) the station
    has no position. Before that table exists, the station names come from
    the region's latest CRW row and the values are the region's combined ones
    (``values_are_region_combined: true``), with no position.

``funding_rounds``
    Rounds with status ``active``, at their region's centre: target, raised,
    remaining gap and deadline (``date`` is the deadline, ``date_kind:
    "deadline"``).

``alerts``
    Regions whose current alert level is ``watch``, ``high`` or ``critical``,
    and regions whose latest stored Bleaching Alert Area level is 1 or more
    (Bleaching Watch and up), with the date of that reading. Alert
    subscriptions and their deliveries are never part of the map.

``donations``
    The 50 most recent paid donations: Solana Pay transfers verified on devnet
    (``status = 'paid'``, with ``paid_at`` and the contribution id as the
    receipt id) and Stripe test-mode payments that succeeded (with their
    creation time). Only the amount, time, payment rail and round are sent: no
    payer or recipient wallet, signature, email or email hash. Each sits at
    its round's region centre.

``ocean``
    Per region, the latest stored non-null value of SST, SST anomaly,
    chlorophyll-a and its anomaly, dissolved oxygen, nitrate and its anomaly,
    each with its own date, unit and source. Readings never measured for a
    region are left out, not shown as zero.

``bleaching_events``
    The agency-reported events in ``threshold/data/backtest_events.json``, at
    their region's centre, with onset and end dates, date precision and the
    named source.

Optional layers
~~~~~~~~~~~~~~~

``verified_ngos`` and ``matching_pools`` belong to features built separately.
They are looked up on every (uncached) build, so they appear once those
features are merged, without a change here:

1. If one of the modules ``services.ngo_portal``, ``services.ngos``,
   ``services.ngo`` (NGOs) or ``services.matching_pools``,
   ``services.matching`` (pools) defines ``map_features(db)``, its list of
   GeoJSON features is used as is (each should carry ``source`` and ``date``).
2. Otherwise the first existing table of ``ngos``, ``ngo_profiles``,
   ``ngo_accounts``, ``ngo_organizations`` (or ``matching_pools``) is read.
   NGOs count as verified only by a ``verified`` flag, a ``status`` of
   ``verified``/``approved`` or a ``verified_at`` date; a table with none of
   these is skipped rather than showing unverified NGOs. Pools are kept when
   ``status`` is ``active``/``open`` (or ``active`` is true). Rows are placed
   at their own ``lat``/``lon``, else their region's (or round's region's)
   centre. Columns whose names suggest contact or payment details (email,
   wallet, address, phone, token, key, hash, bank, account, ...) are never
   sent.
3. With neither, the layer is listed under ``skipped`` with the reason.

Score history (time slider)
~~~~~~~~~~~~~~~~~~~~~~~~~~~

``history`` describes ``region_history``, the daily score recomputed from full
Coral Reef Watch station history by the backtest ingest (see the README's
Backtest section). ``GET /api/v1/map/history?date=YYYY-MM-DD`` returns every
region's stored row on exactly that day (score, level, coverage, DHW, alert
level, source); a region with no row that day has null values and level
``no_data``. Without ``date`` it returns only the range. An impossible date
answers 422. The history score uses only SST anomaly, DHW and Bleaching Alert
Area, so it is not the same number as the live score.

On the page
-----------

- **Map layers** panel (right side): one checkbox per layer with its colour,
  item count, description and how many items have no stored position, a
  legend for the region rings (score scale and the grey "No data" ring), and
  "Not installed yet" for skipped optional layers. Turning **Regions** off
  hides the score rings and labels too.
- **Details panel**: clicking a point on the globe, or an entry in a layer's
  item list, opens the item's details with links to its region page, its
  funding round (``/impact/<round>``), its receipt (``/receipt/<id>``) and its
  https source. Focus moves to its heading; Escape or the close button closes
  it.
- **Score history**: when ``region_history`` is stored, a checkbox turns on a
  date slider (a native range input: arrow keys move a day, Home/End jump to
  the ends). The region rings then show each region's stored score on that
  day; the day is fetched 250 ms after the slider stops.
- **Keyboard and screen readers**: the canvas is pointer-only, so the layer
  lists are the keyboard route to every item, next to the existing region
  link list. Points that share a region centre are drawn slightly apart so
  they do not hide each other; the details still say "region centre".
- **API down**: the panel says "No data" and the globe still starts, showing
  region rings if the region list loads (and the older ocean overlay while the
  map layers are unavailable). The service worker keeps the last answer for
  offline use like every other GET under ``/api/v1``.
- Globe tooltips escape every stored string, since globe.gl renders them as
  HTML. globe.gl itself is still loaded by the existing dynamic import, only
  once the globe is on screen.

Settings
--------

``MAP_LAYERS_CACHE_SECONDS``
    Seconds the layers payload is kept in memory (default 60, 0 = no cache).
