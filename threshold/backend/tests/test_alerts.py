"""Threshold alerts: validation (incl. SSRF), crossings, cooldown, signatures,
no-send default, email opt-in, verify/unsubscribe and admin auth.

DNS, httpx and smtplib are all mocked; no network is touched.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

from config import settings
from services import alerts as svc

PUBLIC_IP = "93.184.215.14"


def _addr(ip: str):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return (family, socket.SOCK_STREAM, 6, "", (ip, 443) if family == socket.AF_INET else (ip, 443, 0, 0))


DNS = {
    "hooks.example.com": [PUBLIC_IP],
    "internal.example.com": ["10.0.0.5"],
    "rebind.example.com": [PUBLIC_IP, "127.0.0.1"],
    "metadata.example.com": ["169.254.169.254"],
    "v6local.example.com": ["::1"],
    "mapped.example.com": ["::ffff:192.168.1.10"],
    "cgnat.example.com": ["100.64.0.1"],
}


def fake_resolve(host, port, *args, **kwargs):
    if host not in DNS:
        raise socket.gaierror(socket.EAI_NONAME, "not found")
    return [_addr(ip) for ip in DNS[host]]


@pytest.fixture(autouse=True)
def alert_env(monkeypatch):
    """Defaults for every test: sending off, no SMTP, mocked DNS, fresh rate limit."""
    for name, value in {
        "alerts_send_enabled": False, "alerts_webhook_secret": "", "alerts_subscribe_rate_limit": 10,
        "alerts_cooldown_hours": 24.0, "alerts_app_url": "", "alerts_public_api_url": "",
        "smtp_host": "", "smtp_port": 587, "smtp_user": "", "smtp_password": "", "alerts_from_email": "",
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(svc, "resolve", fake_resolve)

    def no_http():
        raise AssertionError("unexpected webhook POST")

    def no_smtp():
        raise AssertionError("unexpected SMTP connection")

    monkeypatch.setattr(svc, "make_http_client", no_http)
    monkeypatch.setattr(svc, "make_smtp", no_smtp)
    from routers.alerts import subscribe_limiter

    subscribe_limiter.reset()
    yield
    subscribe_limiter.reset()


class FakeSMTP:
    sent: list = []

    def __init__(self, *a, **k):
        self.logged_in = None
        self.tls = False

    def ehlo(self):
        pass

    def has_extn(self, name):
        return name == "starttls"

    def starttls(self):
        self.tls = True

    def login(self, user, password):
        self.logged_in = user

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "mailer")
    monkeypatch.setattr(settings, "smtp_password", "pw")
    monkeypatch.setattr(settings, "alerts_from_email", "alerts@example.com")
    monkeypatch.setattr(settings, "alerts_public_api_url", "https://api.example.org")
    monkeypatch.setattr(svc, "make_smtp", lambda: FakeSMTP())
    return FakeSMTP.sent


@pytest.fixture
def webhook_sink(monkeypatch):
    """Records webhook POSTs; respond with ``sink.status``."""
    class Sink:
        status = 200
        requests: list = []

    sink = Sink()
    sink.requests = []

    def handler(request):
        sink.requests.append(request)
        return httpx.Response(sink.status)

    monkeypatch.setattr(svc, "make_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    return sink


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["https://hooks.example.com/x", f"https://{PUBLIC_IP}/hook", "https://hooks.example.com:8443/a?b=1"])
def test_webhook_url_accepts_public_https(url):
    assert svc.validate_webhook_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.com/x",           # not https
        "ftp://hooks.example.com/x",
        "https://user:pw@hooks.example.com/x",  # credentials
        "https://localhost/x",
        "https://api.localhost/x",
        "https://printer.local/x",
        "https://127.0.0.1/x",
        "https://10.1.2.3/x",
        "https://192.168.0.1/x",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/x",
        "https://[fe80::1]/x",
        "https://[::ffff:127.0.0.1]/x",
        "https://0.0.0.0/x",
        "https://internal.example.com/x",       # DNS -> private
        "https://rebind.example.com/x",         # one public, one loopback answer
        "https://metadata.example.com/x",       # DNS -> link-local
        "https://v6local.example.com/x",
        "https://mapped.example.com/x",         # IPv4-mapped private
        "https://cgnat.example.com/x",          # 100.64/10
        "https://nxdomain.example.com/x",       # does not resolve
        "https://hooks.example.com:99999/x",    # bad port
        "",
        "https://hooks.example.com/a b",
    ],
)
def test_webhook_url_rejects_ssrf_and_bad_urls(url):
    with pytest.raises(svc.InvalidTarget):
        svc.validate_webhook_url(url)


def test_email_validation():
    assert svc.validate_email(" Reef.Watch+a@Example.ORG ") == "reef.watch+a@example.org"
    for bad in ["no-at-sign", "a@b", "a@@b.com", "a b@c.com", "a@c.com\r\nBcc: x@y.com", "x" * 65 + "@a.com"]:
        with pytest.raises(svc.InvalidTarget):
            svc.validate_email(bad)


def test_mask_target():
    assert svc.mask_target("email", "prakhar@example.org") == "p***@example.org"
    assert svc.mask_target("webhook", "https://hooks.example.com/secret/path?k=1") == "https://hooks.example.com/***"


# ---------------------------------------------------------------------------
# Signature and delivery
# ---------------------------------------------------------------------------
def test_signature_is_hmac_sha256_over_timestamp_and_body(monkeypatch, webhook_sink):
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    svc.post_webhook("https://hooks.example.com/x", {"region_id": "baltic_sea", "score": 7.2})
    req = webhook_sink.requests[0]
    ts = req.headers[svc.TIMESTAMP_HEADER]
    expected = "sha256=" + hmac.new(b"whsec", ts.encode() + b"." + req.content, hashlib.sha256).hexdigest()
    assert req.headers[svc.SIGNATURE_HEADER] == expected
    assert json.loads(req.content) == {"region_id": "baltic_sea", "score": 7.2}


def test_post_webhook_refuses_without_secret_and_rechecks_dns(monkeypatch, webhook_sink):
    with pytest.raises(svc.DeliveryError):
        svc.post_webhook("https://hooks.example.com/x", {})
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    with pytest.raises(svc.DeliveryError):
        svc.post_webhook("https://internal.example.com/x", {})  # DNS now private
    webhook_sink.status = 500
    with pytest.raises(svc.DeliveryError, match="HTTP 500"):
        svc.post_webhook("https://hooks.example.com/x", {})
    assert len(webhook_sink.requests) == 1


# ---------------------------------------------------------------------------
# Crossing detection and evaluation (isolated temp database)
# ---------------------------------------------------------------------------
@pytest.fixture
def eng(tmp_path: Path):
    from database import init_db

    e = create_engine(f"sqlite:///{tmp_path / 'alerts.db'}", future=True)
    init_db(e)
    with e.begin() as conn:
        for rid, name in (("baltic_sea", "Baltic Sea"), ("arabian_sea", "Arabian Sea")):
            conn.execute(
                text("INSERT INTO regions (id, name, lat, lon, primary_threat, alert_level) VALUES (:i, :n, 0, 0, 'hypoxia', 'no_data')"),
                {"i": rid, "n": name},
            )
    return e


def set_scores(e, **scores):
    with e.begin() as conn:
        for rid, score in scores.items():
            conn.execute(
                text("UPDATE regions SET current_score = :s, data_coverage = 0.6, data_as_of = '2026-12-28' WHERE id = :i"),
                {"s": score, "i": rid},
            )


def add_sub(e, channel="webhook", target="https://hooks.example.com/x", region="baltic_sea", threshold=7.0,
            verified=1, active=1, last=None, sid="sub1"):
    with e.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO alert_subscriptions (id, region_id, channel, target, threshold, created_at, active,"
                " verify_token, verified, last_notified_at, unsubscribe_token, link_base) VALUES (:id, :r, :c, :t,"
                " :th, '2026-12-01T00:00:00+00:00', :a, :vt, :v, :last, :ut, 'https://api.example.com')"
            ),
            {"id": sid, "r": region, "c": channel, "t": target, "th": threshold, "a": active, "vt": f"v-{sid}",
             "v": verified, "last": last, "ut": f"unsubscribe-token-{sid}-xxxxxxxxxx"},
        )


def events(e):
    with e.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(text("SELECT * FROM alert_events ORDER BY created_at")).fetchall()]


def test_find_crossings_rules():
    regions = [
        {"id": "a", "name": "A", "current_score": 7.1},
        {"id": "b", "name": "B", "current_score": 8.0},   # was already above
        {"id": "c", "name": "C", "current_score": None},  # null now
        {"id": "d", "name": "D", "current_score": 7.0},   # exactly at threshold counts
        {"id": "e", "name": "E", "current_score": 9.0},   # no previous score: baseline only
        {"id": "f", "name": "F", "current_score": 6.9},
    ]
    previous = {"a": 6.5, "b": 7.5, "c": 6.0, "d": 6.99, "f": 5.0}
    assert [c.region_id for c in svc.find_crossings(regions, previous, 7.0)] == ["a", "d"]


def test_first_run_sets_baseline_without_alerting(eng):
    add_sub(eng)
    set_scores(eng, baltic_sea=8.0)
    summary = svc.evaluate_alerts(eng)
    assert summary["crossings"] == 0 and events(eng) == []
    with eng.connect() as conn:
        assert conn.execute(text("SELECT last_score FROM alert_state WHERE region_id = 'baltic_sea'")).scalar() == 8.0


def test_crossing_is_logged_not_sent_by_default(eng, caplog):
    add_sub(eng)
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng)
    set_scores(eng, baltic_sea=7.4)
    with caplog.at_level("INFO"):
        summary = svc.evaluate_alerts(eng)  # make_http_client raises if called
    assert summary["would_send"] == 1 and summary["sent"] == 0
    assert "would send" in caplog.text
    [ev] = events(eng)
    assert ev["status"] == "would_send" and ev["score"] == 7.4 and ev["previous_score"] == 6.0
    with eng.connect() as conn:
        assert conn.execute(text("SELECT last_notified_at FROM alert_subscriptions")).scalar() is None


def test_null_scores_never_alert_and_keep_baseline(eng):
    add_sub(eng)
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng)
    set_scores(eng, baltic_sea=None)
    assert svc.evaluate_alerts(eng)["crossings"] == 0
    with eng.connect() as conn:
        assert conn.execute(text("SELECT last_score FROM alert_state WHERE region_id = 'baltic_sea'")).scalar() == 6.0
    set_scores(eng, baltic_sea=7.5)  # vs the last real score (6.0)
    assert svc.evaluate_alerts(eng)["crossings"] == 1


def test_webhook_sent_when_enabled_with_payload(eng, monkeypatch, webhook_sink):
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    monkeypatch.setattr(settings, "alerts_app_url", "https://threshold.example.app/")
    add_sub(eng)
    add_sub(eng, sid="unverified", verified=0, active=0)
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng)
    set_scores(eng, baltic_sea=7.25)
    summary = svc.evaluate_alerts(eng)
    assert summary["sent"] == 1 and len(webhook_sink.requests) == 1
    body = json.loads(webhook_sink.requests[0].content)
    assert body["region_id"] == "baltic_sea" and body["name"] == "Baltic Sea"
    assert body["score"] == 7.25 and body["previous_score"] == 6.0
    assert body["data_coverage"] == 0.6 and body["data_as_of"] == "2026-12-28"
    assert body["url"] == "https://threshold.example.app/region/baltic_sea"
    assert body["unsubscribe_url"].startswith("https://api.example.com/api/v1/alerts/unsubscribe/")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT last_notified_at FROM alert_subscriptions WHERE id = 'sub1'")).scalar()


def test_cooldown_blocks_second_alert_within_24h(eng, monkeypatch, webhook_sink):
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    add_sub(eng, last=(now - timedelta(hours=3)).isoformat())
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng, now=now)
    set_scores(eng, baltic_sea=7.5)
    assert svc.evaluate_alerts(eng, now=now)["skipped_cooldown"] == 1
    assert webhook_sink.requests == []
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng, now=now + timedelta(hours=1))
    set_scores(eng, baltic_sea=7.5)
    assert svc.evaluate_alerts(eng, now=now + timedelta(hours=22))["sent"] == 1


def test_all_regions_subscription_gets_one_alert_per_run(eng, monkeypatch, webhook_sink):
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    add_sub(eng, region="all", threshold=5.0)
    set_scores(eng, baltic_sea=4.0, arabian_sea=4.0)
    svc.evaluate_alerts(eng)
    set_scores(eng, baltic_sea=5.5, arabian_sea=6.5)
    summary = svc.evaluate_alerts(eng)
    assert summary == {**summary, "crossings": 2, "sent": 1, "skipped_cooldown": 1}
    assert json.loads(webhook_sink.requests[0].content)["region_id"] == "arabian_sea"  # highest score first


def test_email_alert_and_failed_delivery_recorded(eng, monkeypatch, smtp, webhook_sink):
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    webhook_sink.status = 503
    add_sub(eng, channel="email", target="reef@example.org", sid="mail")
    add_sub(eng, sid="hook")
    set_scores(eng, baltic_sea=6.0)
    svc.evaluate_alerts(eng)
    set_scores(eng, baltic_sea=7.1)
    summary = svc.evaluate_alerts(eng)
    assert summary["sent"] == 1 and summary["failed"] == 1
    msg = smtp[0]
    assert msg["To"] == "reef@example.org" and "Baltic Sea crossed 7" in msg["Subject"]
    assert "unsubscribe-token-mail" in msg.get_content() and "List-Unsubscribe" in msg
    assert {e["status"] for e in events(eng)} == {"sent", "failed"}


def test_pending_email_subscriptions_expire(eng):
    add_sub(eng, channel="email", target="old@example.org", verified=0, active=0)
    svc.evaluate_alerts(eng, now=datetime(2026, 12, 30, tzinfo=timezone.utc))
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM alert_subscriptions")).scalar() == 0


def test_ingestion_runner_calls_alert_evaluation(client, monkeypatch):
    import ingest.runner as runner
    from database import engine

    monkeypatch.setattr(runner, "collect", lambda **kwargs: runner.Collected())  # nothing fetched
    result = runner.run_ingestion(engine)
    assert result["alerts"]["send_enabled"] is False


def test_admin_score_update_runs_alert_evaluation(client, admin_token, monkeypatch):
    import services.alerts as alerts_svc

    calls = []
    real = alerts_svc.evaluate_alerts
    monkeypatch.setattr(alerts_svc, "evaluate_alerts", lambda eng, **kw: calls.append(eng) or real(eng, **kw))
    r = client.post("/api/v1/admin/score-update/sync", headers={"X-Admin-Token": admin_token})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["alerts"]["send_enabled"] is False
    assert len(calls) == 1
    # The background variant runs the evaluator too (TestClient runs background tasks inline).
    r = client.post("/api/v1/admin/score-update", headers={"X-Admin-Token": admin_token})
    assert r.status_code == 200
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def _cleanup():
    from database import engine

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM alert_subscriptions"))
        conn.execute(text("DELETE FROM alert_events"))


@pytest.fixture
def api(client):
    _cleanup()
    yield client
    _cleanup()


def test_status_endpoint(api):
    body = api.get("/api/v1/alerts/status").json()
    assert body == {"email_enabled": False, "webhook_enabled": True, "send_enabled": False, "default_threshold": 7.0,
                    "weekly_brief_email_enabled": False}


def test_email_subscribe_409_when_not_configured(api):
    r = api.post("/api/v1/alerts/subscribe", json={"region_id": "baltic_sea", "channel": "email", "target": "a@example.org"})
    assert r.status_code == 409 and r.json()["detail"] == "email alerts not configured"


def test_webhook_subscribe_stored_inactive_by_default(api):
    r = api.post("/api/v1/alerts/subscribe", json={"region_id": "baltic_sea", "channel": "webhook", "target": "https://hooks.example.com/x"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "stored_inactive" and body["threshold"] == 7.0
    assert "/api/v1/alerts/unsubscribe/" in body["unsubscribe_url"]
    # duplicate: same row, no second insert
    again = api.post("/api/v1/alerts/subscribe", json={"region_id": "baltic_sea", "channel": "webhook", "target": "https://hooks.example.com/x"})
    assert again.json()["id"] == body["id"]


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"region_id": "baltic_sea", "channel": "webhook", "target": "https://10.0.0.1/x"}, 400),
        ({"region_id": "baltic_sea", "channel": "webhook", "target": "https://internal.example.com/x"}, 400),
        ({"region_id": "baltic_sea", "channel": "webhook", "target": "http://hooks.example.com/x"}, 400),
        ({"region_id": "atlantis", "channel": "webhook", "target": "https://hooks.example.com/x"}, 404),
        ({"region_id": "baltic_sea", "channel": "sms", "target": "123"}, 422),
        ({"region_id": "baltic_sea", "channel": "webhook", "target": "https://hooks.example.com/x", "threshold": 11}, 422),
        ({"region_id": "baltic_sea", "channel": "webhook", "target": "https://hooks.example.com/x", "threshold": 0}, 422),
    ],
)
def test_subscribe_validation(api, payload, code):
    assert api.post("/api/v1/alerts/subscribe", json=payload).status_code == code


def test_webhook_subscribe_with_sending_enabled_runs_signed_test(api, monkeypatch, webhook_sink):
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    r = api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/x"})
    assert r.status_code == 409 and r.json()["detail"] == "webhook alerts not configured"
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    webhook_sink.status = 404
    assert api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/x"}).status_code == 400
    webhook_sink.status = 204
    r = api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/x", "threshold": 8})
    assert r.json()["status"] == "active" and r.json()["region_id"] == "all"
    assert json.loads(webhook_sink.requests[-1].content)["type"] == "test"
    assert svc.SIGNATURE_HEADER in webhook_sink.requests[-1].headers


def test_email_double_opt_in_verify_and_unsubscribe(api, smtp):
    r = api.post("/api/v1/alerts/subscribe", json={"region_id": "baltic_sea", "channel": "email", "target": "Reef@Example.org", "threshold": 6.5})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending_verification" and r.json()["unsubscribe_url"] is None
    [msg] = smtp
    assert msg["To"] == "reef@example.org"
    link = next(line for line in msg.get_content().splitlines() if "/alerts/verify/" in line)
    token = link.rsplit("/", 1)[-1]
    # The response never leaks the token (no self-verification for someone else's inbox).
    assert token not in r.text
    # A repeat sign-up sends no second email.
    api.post("/api/v1/alerts/subscribe", json={"region_id": "baltic_sea", "channel": "email", "target": "reef@example.org", "threshold": 6.5})
    assert len(smtp) == 1

    assert api.get("/api/v1/alerts/verify/not-a-real-token-xxxxxxxxxxxx").status_code == 404
    ok = api.get(f"/api/v1/alerts/verify/{token}")
    assert ok.status_code == 200 and "Alert confirmed" in ok.text
    from database import engine

    with engine.connect() as conn:
        row = conn.execute(text("SELECT active, verified, unsubscribe_token FROM alert_subscriptions")).fetchone()
    assert row.active == 1 and row.verified == 1
    gone = api.get(f"/api/v1/alerts/unsubscribe/{row.unsubscribe_token}")
    assert gone.status_code == 200 and "Unsubscribed" in gone.text
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM alert_subscriptions")).scalar() == 0
    assert api.get(f"/api/v1/alerts/unsubscribe/{row.unsubscribe_token}").status_code == 404


def test_subscribe_rate_limited_per_ip(api, monkeypatch):
    monkeypatch.setattr(settings, "alerts_subscribe_rate_limit", 2)
    for i in range(2):
        api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": f"https://hooks.example.com/{i}"})
    r = api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/9"})
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_admin_list_requires_token_and_masks_targets(api, admin_token, smtp):
    api.post("/api/v1/alerts/subscribe", json={"channel": "email", "target": "prakhar@example.org"})
    api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/s3cr3tpath"})
    assert api.get("/api/v1/alerts").status_code == 403
    assert api.get("/api/v1/alerts", headers={"X-Admin-Token": "wrong"}).status_code == 403
    r = api.get("/api/v1/alerts", headers={"X-Admin-Token": admin_token})
    assert r.status_code == 200
    targets = sorted(s["target"] for s in r.json()["subscriptions"])
    assert targets == ["https://hooks.example.com/***", "p***@example.org"]
    assert "s3cr3tpath" not in r.text and "prakhar" not in r.text
    assert "verify_token" not in r.text and "unsubscribe_token" not in r.text
    assert r.json()["events"] == []


def test_admin_activate_webhook(api, admin_token, monkeypatch, webhook_sink):
    sid = api.post("/api/v1/alerts/subscribe", json={"channel": "webhook", "target": "https://hooks.example.com/x"}).json()["id"]
    hdr = {"X-Admin-Token": admin_token}
    assert api.post(f"/api/v1/alerts/{sid}/activate").status_code == 403
    assert api.post(f"/api/v1/alerts/{sid}/activate", headers=hdr).status_code == 409
    monkeypatch.setattr(settings, "alerts_send_enabled", True)
    monkeypatch.setattr(settings, "alerts_webhook_secret", "whsec")
    r = api.post(f"/api/v1/alerts/{sid}/activate", headers=hdr)
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert len(webhook_sink.requests) == 1


def test_email_alerts_need_a_configured_link_base(api, monkeypatch):
    """Confirmation links must not be built from the caller's Host header."""
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "alerts_from_email", "alerts@example.com")
    monkeypatch.setattr(settings, "alerts_public_api_url", "")
    assert svc.email_configured() is False
