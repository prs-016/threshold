Threshold alerts
================

People can ask to be told when a region crosses into the critical window. The
frontend's "Get alerts" button (on each region brief, and on the triage queue
for any region) opens a short form: a webhook URL or an email address, and a
threshold score (default 7.0, the start of the "critical" alert level).

Code: ``backend/routers/alerts.py`` (API) and ``backend/services/alerts.py``
(validation, crossing detection, delivery). Evaluation runs at the end of every
ingestion run (``backend/ingest/runner.py``, after the rescore) and after an
admin rescore (``POST /api/v1/admin/score-update`` and ``/score-update/sync``).
Only one evaluation runs at a time, so two rescores that finish together do not
alert twice.

When an alert fires
-------------------

The evaluator keeps the last non-null score per region in ``alert_state``. A
subscription matches when, since the previous run, the region's score went from
below its threshold to at or above it.

- A null score never triggers an alert and never replaces the stored score.
- A region seen for the first time only sets the baseline.
- A subscription gets at most one alert per ``ALERTS_COOLDOWN_HOURS`` (24 by
  default). An ``"all"`` subscription hears about the highest-scoring region
  first; other crossings in that window are recorded as ``skipped_cooldown``.
- Every decision is written to ``alert_events``: ``sent``, ``failed``,
  ``would_send`` or ``skipped_cooldown``.
- Unconfirmed email sign-ups are deleted after 7 days.

Nothing is delivered unless ``ALERTS_SEND_ENABLED=1``. With it off (the
default) the evaluator logs "would send" for each match.

Webhooks
--------

- Must be ``https://`` with a public host. Refused: ``localhost`` and local
  names (``.local``, ``.internal`` and so on), credentials in the URL, and any
  IP literal or DNS answer in a private, loopback, link-local, multicast,
  reserved, carrier-grade NAT or unspecified range, including IPv4-mapped IPv6.
- The check runs at sign-up and again before every POST, and redirects are
  never followed.
- With ``ALERTS_SEND_ENABLED=1`` a signed test POST (``"type": "test"``) must
  get a 2xx answer at sign-up, and the subscription is active at once. With
  sending off, the webhook is stored inactive; an admin can later turn it on
  with ``POST /api/v1/alerts/{id}/activate``, which sends the same test POST.
- Webhooks are never sent without ``ALERTS_WEBHOOK_SECRET``.

Each alert is a JSON POST::

    {
      "type": "threshold_crossed",
      "region_id": "baltic_sea",
      "name": "Baltic Sea",
      "score": 7.25,
      "previous_score": 6.9,
      "threshold": 7.0,
      "data_coverage": 0.62,
      "data_as_of": "2026-12-28",
      "url": "https://your-frontend/region/baltic_sea",
      "unsubscribe_url": "https://your-api/api/v1/alerts/unsubscribe/<token>"
    }

``url`` is null when ``ALERTS_APP_URL`` is unset. Headers:
``X-Threshold-Timestamp`` (Unix seconds) and
``X-Threshold-Signature: sha256=<hex>``, where ``<hex>`` is
HMAC-SHA256(``ALERTS_WEBHOOK_SECRET``, ``"<timestamp>.<raw body>"``). To verify,
recompute it over the raw request body, compare in constant time, and reject
old timestamps.

Email
-----

Email needs ``SMTP_HOST`` and ``ALERTS_FROM_EMAIL`` (``SMTP_PORT`` defaults to
587 with STARTTLS; 465 uses implicit TLS; ``SMTP_USER``/``SMTP_PASSWORD`` log in
when set, and only over TLS). Without them, an email sign-up answers
``409 email alerts not configured``.

Sign-up is double opt-in: the server sends one confirmation email with a
``/api/v1/alerts/verify/{token}`` link, and nothing else goes out until it is
opened. The API response never contains the token. A repeat sign-up for the
same address, region and threshold sends no second email. Alerts are plain
text with the region link and an unsubscribe link (also as ``List-Unsubscribe``
with one-click ``POST`` support).

Privacy
-------

Only what the person enters is stored: the target, region and threshold. The
unsubscribe link deletes the row. The admin list masks targets
(``p***@example.org``, ``https://host/***``) and never shows tokens.

Abuse limits
------------

``POST /alerts/subscribe`` allows ``ALERTS_SUBSCRIBE_RATE_LIMIT`` requests per
client IP per hour (10 by default, 0 turns it off; the limiter is per process).

Known limits
------------

- The webhook host is resolved again before each POST, but the HTTP client
  then resolves it once more to connect, so a DNS answer that changes in that
  instant (DNS rebinding) is not fully excluded.
- The unsubscribe link works with a plain ``GET`` so it can be clicked from any
  mail client. Some mail security scanners open links automatically, which can
  remove an alert by accident.
- On a host without a persistent disk (Render's free plan), SQLite
  subscriptions are lost on restart. Point ``DATABASE_URL`` at a persistent
  database to keep them.
- Email alerts stay off until ``ALERTS_PUBLIC_API_URL`` is set (for example
  ``https://threshold-api.onrender.com``), because confirmation links must not be
  built from the request's ``Host`` header, which a caller controls. Webhook
  unsubscribe links fall back to the request URL when it is unset.
- The evaluator is per process: with several API workers sharing one database,
  two workers that rescore at the same moment could each alert once.
