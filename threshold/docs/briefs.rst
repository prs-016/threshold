Weekly region briefs
====================

Once a week THRESHOLD writes a short brief for each monitored region, about
120 to 180 words, from data it has stored. Nothing comes from outside the
database: every figure in a brief is a stored value, and each sentence points
to the facts it uses.

On the site, the region page has a **Weekly brief** card (with its numbered
sources and a **Past weeks** list), and ``/brief`` ("This week" in the menu)
shows every region's newest brief on one page.

What goes into a brief
----------------------

A brief covers one ISO week, Monday to Sunday (UTC dates). For that week and
region the backend collects these facts, each with a short id:

.. list-table::
   :header-rows: 1
   :widths: 18 82

   * - Id
     - Fact
   * - ``week``
     - The ISO week and its dates.
   * - ``score``
     - The newest daily threshold score in the week
       (``region_features.threshold_proximity_score``) and its alert band.
   * - ``score_change``
     - The change from the last scored day in the 7 days before the week, or,
       if there is none, from the week's first scored day.
   * - ``dhw``, ``sst_anomaly``
     - The newest Degree Heating Weeks and SST anomaly values in the week.
   * - ``co2``
     - The newest Mauna Loa daily CO2 value in the week (a global background
       value, not a regional one).
   * - ``chlorophyll``
     - The newest satellite chlorophyll-a composite on or before the week's
       end, within ``OCEAN_SPARSE_WINDOW_DAYS``, with its anomaly when stored.
   * - ``funding_gap``
     - The region's funding gap as stored when the brief is written.
   * - ``open_rounds``, ``round1`` ...
     - How many funding rounds are open, and up to three of them with raised,
       target and deadline.
   * - ``donations``
     - Contributions THRESHOLD recorded for the region's rounds that week: the
       count and total from its own contribution records (a Solana Pay
       transfer is counted once, not twice).
   * - ``news1`` ...
     - The newest GDELT headlines stored for the region that week
       (``BRIEFS_NEWS_LIMIT``, default 5), each with its link.

A value that was not measured is not a fact. Its name is listed under
``not_measured`` and the brief may say it was not measured; it never gets a
number.

How a brief is written
----------------------

**With** ``GEMINI_API_KEY`` **set**, Gemini (``GEMINI_MODEL``, the same client
the rest of the backend uses) gets the region name, the ISO week and the facts
as JSON: id, label and display text only, no links. It must return sentences,
each with the ids it cites. Before anything is stored, each sentence is
checked and dropped when:

- it cites no id, or any id that was not given;
- it holds a number that does not appear in the facts (thousands separators,
  signs and trailing zeros are ignored, so ``6.10`` matches ``6.1`` but ``6.4``
  does not match ``6.42``; ``$9 million`` does not match ``$9,000,000``);
- it holds a URL.

If fewer than 3 sentences or 60 words survive, or the call fails or times
out, the brief is written from the template instead.

**Without a key** (or after such a failure) the brief comes from a fixed
template that turns the same facts into sentences, also with citations.

Each stored brief says which way it was written: ``method`` is ``gemini`` or
``template``, and ``note`` gives the reason for the template
(``no_gemini_key``, ``gemini_failed``, ``gemini_output_rejected``) and how many
model sentences were dropped. The UI shows this under the text.

The checks keep invented numbers and made-up sources out. They cannot prove
that a sentence's wording matches its facts; that is why each sentence shows
its sources.

Storage and schedule
--------------------

Briefs live in the ``region_briefs`` table, one row per region and ISO week:
region, week and its dates, text, method, model, note, the facts used (JSON),
the sentences with their citations (JSON) and the time written. The table is
created on first use.

A stored week is never rewritten unless an admin passes ``force=true``.

``POST /api/v1/admin/briefs/generate`` (``X-Admin-Token``) writes the briefs:

- ``week=2026-W52``: the ISO week. Default: the last complete week (the one
  that ended on the most recent Sunday).
- ``force=true``: rewrite weeks that are already stored.
- ``region=<id>`` (repeatable): only these regions.

The answer lists what was generated (with the method per region), what was
skipped, and the email summary.

The repository's GitHub Actions workflow ``.github/workflows/weekly-briefs.yml``
calls that endpoint every Monday at 07:00 UTC and can be run by hand with a
week and ``force``. It needs the ``ADMIN_TOKEN`` repository secret and a
``THRESHOLD_API_URL`` repository variable (the backend's https URL); without
them it prints a notice and stops.

.. note::

   On Render's free plan the SQLite database is rebuilt on each start, so
   stored briefs do not survive a restart. The next scheduled run writes the
   last complete week again; older weeks are gone. Use a persistent database
   to keep the history.

Reading briefs
--------------

- ``GET /api/v1/briefs/latest``: every region with its newest brief, or
  ``null`` when it has none.
- ``GET /api/v1/briefs/regions/{id}/latest``: one region's newest brief (404
  when none is stored).
- ``GET /api/v1/briefs/regions/{id}?limit=12``: past briefs, newest first
  (``limit`` 1 to 104).
- ``GET /api/v1/briefs/regions/{id}/{iso_week}``: one stored week.

Each brief has ``text``, ``sentences`` (``text`` and ``cites``), ``facts``
(``id``, ``label``, ``display``, and ``value``, ``date``, ``source`` or ``url``
where known), ``not_measured``, ``method``, ``model``, ``note``, the week and
its dates, and ``created_at``.

Status feeds
------------

The public status feeds (see :doc:`open-data`) also list stored briefs, one
item per region and week, with the id
``threshold-region-brief:<region_id>:<iso_week>``, the brief as the item text,
the time written as the publication time and, in JSON Feed, a ``_threshold``
object with ``type: "weekly_brief"``. ``?region=`` applies to briefs too, and
``?briefs=false`` leaves them out.

Weekly brief by email
---------------------

Off by default, in two places:

- the server: ``BRIEFS_EMAIL_ENABLED=1``, and email alerts must already work
  (``ALERTS_SEND_ENABLED=1``, ``SMTP_HOST``, ``ALERTS_FROM_EMAIL``,
  ``ALERTS_PUBLIC_API_URL``; see :doc:`alerts`);
- the subscriber: when the server offers it, the alert form shows an
  unticked **Also email me the weekly brief** box for email alerts. It is sent
  only after the usual confirmation link is opened.

After each generation run, every confirmed email subscriber who opted in gets
that week's brief for their region (or all regions for an "any region"
alert), once per week. Each email lists the headline links, a link that stops
only the weekly brief (``/api/v1/briefs/email/stop/{token}``, also sent as
``List-Unsubscribe``) and the link that deletes the whole alert.

Settings
--------

``GEMINI_API_KEY``, ``GEMINI_MODEL``
   Optional. Without a key every brief comes from the template.
``BRIEFS_NEWS_LIMIT``
   GDELT headlines per brief (default 5).
``BRIEFS_EMAIL_ENABLED``
   ``1`` to email opted-in subscribers (default ``0``).
