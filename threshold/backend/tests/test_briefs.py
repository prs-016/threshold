"""Weekly region briefs: facts, validation, template, Gemini path (mocked),
storage, endpoints, feed items and the opt-in email.

Most tests run on a temp database with hand-written rows so every fact is
checked exactly. One test runs on the fixture-ingested session database and
removes what it wrote. No network: Gemini and SMTP are replaced by fakes.
"""
from __future__ import annotations

import json
from datetime import date
from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from services import briefs as svc

WEEK = "2026-W52"  # Monday 2026-12-21 to Sunday 2026-12-27
GBR = "great_barrier_reef"


# ---------------------------------------------------------------------------
# ISO weeks
# ---------------------------------------------------------------------------
def test_iso_week_helpers() -> None:
    assert svc.parse_iso_week("2026-W52") == (2026, 52)
    assert svc.week_bounds(WEEK) == (date(2026, 12, 21), date(2026, 12, 27))
    assert svc.week_of(date(2027, 1, 1)) == "2026-W53"
    assert svc.last_complete_week(date(2026, 12, 30)) == "2026-W52"
    assert svc.last_complete_week(date(2026, 12, 28)) == "2026-W52"  # Monday: last week just ended
    assert svc.last_complete_week(date(2026, 12, 27)) == "2026-W51"  # Sunday: this week is not over
    for bad in ("2026-52", "2026-W5", "2025-W53", "W52", ""):
        with pytest.raises(ValueError):
            svc.parse_iso_week(bad)


# ---------------------------------------------------------------------------
# Temp database with known rows
# ---------------------------------------------------------------------------
def _fill(eng) -> None:
    rows = [
        # (date, score, dhw, sst_anomaly, co2, chl, chl_anom)
        ("2026-12-12", 9.9, None, None, None, None, None),   # older than the 7 days before: ignored
        ("2026-12-19", 6.10, 3.0, 1.10, None, None, None),   # baseline for the change
        ("2026-12-22", 6.30, 3.8, 1.40, None, None, None),
        ("2026-12-27", 6.42, 4.1, 1.62, None, None, None),
        ("2026-12-28", 9.0, 9.0, 3.0, None, None, None),     # next week: ignored
        ("2026-12-01", None, None, None, None, 0.31, 0.05),  # monthly chlorophyll composite
    ]
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO region_features (region_id, date, threshold_proximity_score, dhw_current, sst_anomaly,"
                " co2_regional_ppm, chlorophyll_mg_m3, chlorophyll_anomaly, scientific_event_flag, source)"
                " VALUES (:r, :d, :s, :dhw, :sst, :co2, :chl, :ca, 0, 'noaa_crw:test')"
            ),
            [{"r": GBR, "d": d, "s": s, "dhw": dhw, "sst": sst, "co2": co2, "chl": chl, "ca": ca}
             for d, s, dhw, sst, co2, chl, ca in rows],
        )
        conn.execute(text("INSERT INTO co2_daily (date, ppm, source) VALUES ('2026-12-26', 424.1, 'test'),"
                          " ('2026-12-29', 430.0, 'test')"))
        conn.execute(text("UPDATE regions SET funding_gap = 9000000 WHERE id = :r"), {"r": GBR})
        conn.execute(text("UPDATE funding_rounds SET raised_amount = 150 WHERE region_id = :r"), {"r": GBR})
        rid = conn.execute(text("SELECT id FROM funding_rounds WHERE region_id = :r"), {"r": GBR}).scalar()
        other = conn.execute(text("SELECT id FROM funding_rounds WHERE region_id = 'baltic_sea'")).scalar()
        tx = [
            ("t1", rid, 0, 100.0, "2026-12-22T10:00:00+00:00", "memo"),
            ("t2", rid, 0, 50.0, "2026-12-27T23:00:00+00:00", None),
            ("t3", rid, 0, 50.0, "2026-12-27T23:00:00+00:00", "solana_pay"),  # transfer row beside t2: not counted
            ("t4", rid, 1, 70.0, "2026-12-23T10:00:00+00:00", "memo"),        # disbursement
            ("t5", rid, 0, 999.0, "2026-12-28T00:00:00+00:00", "memo"),       # next week
            ("t6", other, 0, 999.0, "2026-12-23T00:00:00+00:00", "memo"),     # other region
        ]
        conn.execute(
            text(
                "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id, tranche,"
                " timestamp, status, record_type) VALUES (:h, 'a', 'b', :amt, '{}', :rid, :tr, :ts, 'mock', :rt)"
            ),
            [{"h": h, "rid": r, "tr": tr, "amt": amt, "ts": ts, "rt": rt} for h, r, tr, amt, ts, rt in tx],
        )
        news = [
            ("gdelt_a", "Reef heat stress grows", "example.org", "2026-12-26", "https://example.org/a", "gdelt"),
            ("gdelt_b", "Scientists survey corals", "news.example", "2026-12-21", "https://news.example/b", "gdelt"),
            ("gdelt_c", "Old story", "example.org", "2026-12-14", "https://example.org/c", "gdelt"),
            ("rw_d", "Relief report", "relief.example", "2026-12-24", "https://relief.example/d", "reliefweb"),
        ]
        conn.execute(
            text(
                "INSERT INTO news_reports (id, region_id, title, source_type, source_org, date, url)"
                " VALUES (:id, :r, :t, :st, :org, :d, :u)"
            ),
            [{"id": i, "r": GBR, "t": t, "org": org, "d": d, "u": u, "st": st} for i, t, org, d, u, st in news],
        )


@pytest.fixture
def temp_db(tmp_path):
    from database import init_db
    from seed import seed

    eng = create_engine(f"sqlite:///{tmp_path / 'briefs.db'}")
    init_db(eng)
    seed(eng)
    _fill(eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False, future=True)
    yield eng, factory
    eng.dispose()


@pytest.fixture
def brief_client(client, temp_db, monkeypatch):
    from database import get_db
    from main import app

    eng, factory = temp_db

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(svc.settings, "public_app_url", "")
    yield client, eng, factory
    app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------
def test_collect_facts_reads_only_the_week(temp_db) -> None:
    _, factory = temp_db
    with factory() as db:
        fs = svc.collect_facts(db, GBR, WEEK)
    f = {x.id: x for x in fs.facts}
    assert f["week"].display == "2026-W52 (2026-12-21 to 2026-12-27)"
    assert f["score"].value == 6.42 and f["score"].display == "6.42 of 10 (high) on 2026-12-27"
    assert f["score_change"].value == pytest.approx(0.32)
    assert f["score_change"].display == "+0.32 since 6.10 on 2026-12-19"
    assert f["dhw"].display == "4.1 °C-weeks on 2026-12-27"
    assert f["sst_anomaly"].display == "+1.62 °C on 2026-12-27"
    assert f["co2"].display == "424.1 ppm on 2026-12-26"  # co2_daily fallback, inside the week
    assert f["chlorophyll"].display == "0.31 mg/m³ in the composite dated 2026-12-01 (anomaly +0.05 mg/m³)"
    assert f["funding_gap"].display == "$9,000,000"
    assert f["open_rounds"].value == 1
    assert f["round1"].display.endswith("$150 raised of $10,500,000, deadline " + f["round1"].display.rsplit(" ", 1)[-1])
    assert f["donations"].display == "2 contributions totalling $150"
    assert [f["news1"].url, f["news2"].url] == ["https://example.org/a", "https://news.example/b"]
    assert "news3" not in f  # older headline and the non-GDELT report are left out
    assert fs.not_measured == []


def test_missing_values_are_not_facts(temp_db) -> None:
    _, factory = temp_db
    with factory() as db:
        fs = svc.collect_facts(db, "baltic_sea", WEEK)
        with pytest.raises(LookupError):
            svc.collect_facts(db, "atlantis", WEEK)
    ids = fs.ids()
    for absent in ("score", "score_change", "dhw", "sst_anomaly", "chlorophyll", "news1"):
        assert absent not in ids
    assert "daily threshold score" in fs.not_measured and "GDELT headlines" in fs.not_measured
    assert fs.get("co2").display == "424.1 ppm on 2026-12-26"  # global background value
    assert fs.get("donations").display.startswith("1 contribution totalling $999")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _facts(temp_db):
    _, factory = temp_db
    with factory() as db:
        return svc.collect_facts(db, GBR, WEEK)


def test_validation_drops_bad_citations_and_numbers(temp_db) -> None:
    fs = _facts(temp_db)
    kept, dropped = svc.validate_sentences([
        {"text": "The score reached 6.42 [score].", "cites": ["score"]},          # kept, bracket removed
        {"text": "Heat stress hit 4.1 °C-weeks.", "cites": ["dhw", "made_up"]},   # unknown id
        {"text": "Heat stress rose sharply.", "cites": []},                        # no citation
        {"text": "The score will reach 7.5 next month.", "cites": ["score"]},     # number not in facts
        {"text": "The score rose 0.32 from 6.10.", "cites": ["score_change"]},    # 6.10 == 6.1, sign ignored
        {"text": "CO2 was 424.1 ppm in 2026-W52.", "cites": ["co2", "week"]},     # CO2's 2 is not a number
        {"text": "Read more at https://example.org/a", "cites": ["news1"]},        # URL
        {"text": "The gap is $9,000,000.", "cites": ["funding_gap"]},
        {"text": "The gap is $9 million.", "cites": ["funding_gap"]},              # 9 is not in the facts
        "not a dict",
    ], fs)
    assert [k["text"] for k in kept] == [
        "The score reached 6.42.", "The score rose 0.32 from 6.10.", "CO2 was 424.1 ppm in 2026-W52.",
        "The gap is $9,000,000.",
    ]
    assert [d["reason"] for d in dropped] == [
        "unknown_citation", "no_citation", "number_not_in_facts", "url_in_text", "number_not_in_facts", "malformed",
    ]


def test_template_cites_facts_and_passes_validation(temp_db) -> None:
    fs = _facts(temp_db)
    sentences = svc.template_sentences(fs)
    kept, dropped = svc.validate_sentences(sentences, fs)
    assert dropped == [] and len(kept) == len(sentences)
    words = svc.word_count(kept)
    assert 100 <= words <= 200, words
    joined = " ".join(s["text"] for s in kept)
    assert "6.42 of 10 (high)" in joined and "+0.32" in joined and '"Reef heat stress grows"' in joined
    assert all(c in fs.ids() for s in kept for c in s["cites"])


def test_template_for_a_region_with_no_measurements(temp_db) -> None:
    _, factory = temp_db
    with factory() as db:
        fs = svc.collect_facts(db, "baltic_sea", WEEK)
    kept, dropped = svc.validate_sentences(svc.template_sentences(fs), fs)
    assert dropped == []
    text_ = " ".join(s["text"] for s in kept)
    assert "No daily threshold score was stored for Baltic Sea in 2026-W52." in text_
    assert "No GDELT headlines were stored" in text_


# ---------------------------------------------------------------------------
# Writing: template vs Gemini (mocked)
# ---------------------------------------------------------------------------
GOOD = [
    {"text": "The Great Barrier Reef's daily threshold score was 6.42 of 10 on 2026-12-27, in the high band.",
     "cites": ["score"]},
    {"text": "That is a rise of 0.32 since 6.10 on 2026-12-19, so heat stress kept building through the week.",
     "cites": ["score_change"]},
    {"text": "Degree Heating Weeks reached 4.1 °C-weeks and the sea surface temperature anomaly was +1.62 °C.",
     "cites": ["dhw", "sst_anomaly"]},
    {"text": "The funding gap stands at $9,000,000, with one round open and 2 contributions totalling $150 this week.",
     "cites": ["funding_gap", "open_rounds", "donations"]},
    {"text": "News coverage included a headline titled Reef heat stress grows.", "cites": ["news1"]},
    {"text": "Bleaching will certainly reach 80% by March.", "cites": ["score"]},  # dropped
]


def _gemini(monkeypatch, result):
    from services import gemini_service

    calls = []

    async def fake(facts):
        calls.append(facts)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(gemini_service, "gemini_enabled", lambda: True)
    monkeypatch.setattr(gemini_service, "write_brief_sentences", fake)
    return calls


@pytest.mark.anyio
async def test_gemini_brief_keeps_only_valid_sentences(temp_db, monkeypatch) -> None:
    calls = _gemini(monkeypatch, GOOD)
    brief = await svc.write_brief(_facts(temp_db))
    assert brief.method == "gemini" and brief.dropped == 1 and brief.note is None
    assert "80%" not in brief.text and brief.text.startswith("The Great Barrier Reef's daily threshold score was 6.42")
    assert len(brief.sentences) == 5
    # The model is given the facts and nothing else from the database.
    assert {f["id"] for f in calls[0]["facts"]} >= {"score", "dhw", "news1"}


@pytest.mark.anyio
@pytest.mark.parametrize("result, note", [
    (None, "gemini_failed"),
    (RuntimeError("boom"), "gemini_failed"),
    ([{"text": "Everything is fine at 99.", "cites": ["score"]}], "gemini_output_rejected"),
])
async def test_gemini_failure_falls_back_to_template(temp_db, monkeypatch, result, note) -> None:
    _gemini(monkeypatch, result)
    brief = await svc.write_brief(_facts(temp_db))
    assert brief.method == "template" and brief.note == note
    assert "6.42 of 10 (high)" in brief.text


@pytest.mark.anyio
async def test_no_key_uses_template(temp_db) -> None:
    brief = await svc.write_brief(_facts(temp_db))  # conftest turns Gemini off
    assert brief.method == "template" and brief.note == "no_gemini_key" and brief.model is None


@pytest.mark.anyio
async def test_gemini_helper_without_key_returns_none() -> None:
    from services import gemini_service

    assert await gemini_service.write_brief_sentences({"facts": []}) is None


class _FakeModels:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.answer, Exception):
            raise self.answer
        return type("Resp", (), {"text": self.answer})()


@pytest.mark.anyio
@pytest.mark.parametrize("answer, expected", [
    ('{"sentences": [{"text": "A.", "cites": ["score"]}]}', [{"text": "A.", "cites": ["score"]}]),
    ("not json", None),
    ('{"other": 1}', None),
    (RuntimeError("quota"), None),
])
async def test_gemini_helper_parses_the_answer(monkeypatch, answer, expected) -> None:
    from services import gemini_service

    models = _FakeModels(answer)
    client = type("C", (), {"aio": type("A", (), {"models": models})()})()
    monkeypatch.setattr(gemini_service, "gemini_enabled", lambda: True)
    monkeypatch.setattr(gemini_service, "_client", lambda: client)
    assert await gemini_service.write_brief_sentences({"region_name": "X", "facts": []}) == expected
    assert models.calls[0]["model"] == gemini_service.settings.gemini_model


def test_prompt_holds_only_ids_labels_and_displays(temp_db) -> None:
    from services import gemini_service

    fs = _facts(temp_db)
    prompt = gemini_service.brief_prompt(fs.as_dict())
    payload = json.loads(prompt.split("Facts:\n", 1)[1])
    assert all(set(f) <= {"id", "label", "display"} for f in payload["facts"])
    assert "https://example.org/a" not in prompt  # links stay out of the model's input


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def test_generate_needs_admin(brief_client) -> None:
    client, *_ = brief_client
    assert client.post("/api/v1/admin/briefs/generate").status_code == 403


def test_generate_store_and_read(brief_client, admin_token) -> None:
    client, eng, _ = brief_client
    h = {"X-Admin-Token": admin_token}
    r = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["iso_week"] == WEEK and len(body["generated"]) == 8 and body["skipped"] == []
    assert {g["method"] for g in body["generated"]} == {"template"}
    assert body["email"]["enabled"] is False

    # A stored week is not rewritten without force.
    with eng.begin() as conn:
        conn.execute(text("UPDATE region_briefs SET text = 'kept' WHERE region_id = :r"), {"r": GBR})
    again = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}", headers=h).json()
    assert again["generated"] == [] and len(again["skipped"]) == 8
    assert client.get(f"/api/v1/briefs/regions/{GBR}/latest").json()["text"] == "kept"
    forced = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}&force=true&region={GBR}", headers=h).json()
    assert [g["region_id"] for g in forced["generated"]] == [GBR] and forced["force"] is True

    latest = client.get(f"/api/v1/briefs/regions/{GBR}/latest").json()
    assert latest["iso_week"] == WEEK and latest["method"] == "template" and latest["note"] == "no_gemini_key"
    assert latest["week_start"] == "2026-12-21" and latest["week_end"] == "2026-12-27"
    assert "6.42 of 10 (high)" in latest["text"]
    assert any(f["id"] == "news1" and f["url"] == "https://example.org/a" for f in latest["facts"])
    assert all(c in {f["id"] for f in latest["facts"]} for s in latest["sentences"] for c in s["cites"])

    client.post("/api/v1/admin/briefs/generate?week=2026-W51", headers=h)
    history = client.get(f"/api/v1/briefs/regions/{GBR}").json()
    assert [b["iso_week"] for b in history] == ["2026-W52", "2026-W51"]
    assert client.get(f"/api/v1/briefs/regions/{GBR}?limit=1").json()[0]["iso_week"] == "2026-W52"
    assert client.get(f"/api/v1/briefs/regions/{GBR}/2026-W51").json()["iso_week"] == "2026-W51"

    everything = client.get("/api/v1/briefs/latest").json()
    assert len(everything) == 8 and all(e["brief"]["iso_week"] == WEEK for e in everything)


def test_endpoint_errors(brief_client, admin_token) -> None:
    client, *_ = brief_client
    h = {"X-Admin-Token": admin_token}
    assert client.get(f"/api/v1/briefs/regions/{GBR}/latest").status_code == 404  # nothing stored yet
    assert client.get("/api/v1/briefs/regions/atlantis/latest").status_code == 404
    assert client.get("/api/v1/briefs/regions/atlantis").status_code == 404
    assert client.get(f"/api/v1/briefs/regions/{GBR}/2026-W99").status_code == 422
    assert client.get(f"/api/v1/briefs/regions/{GBR}/2026-W40").status_code == 404
    assert client.post("/api/v1/admin/briefs/generate?week=2026-52", headers=h).status_code == 422
    assert client.post("/api/v1/admin/briefs/generate?region=atlantis", headers=h).status_code == 404
    latest = client.get("/api/v1/briefs/latest").json()
    assert len(latest) == 8 and all(e["brief"] is None for e in latest)


def test_generate_defaults_to_last_complete_week(brief_client, admin_token, monkeypatch) -> None:
    client, *_ = brief_client
    monkeypatch.setattr(svc, "last_complete_week", lambda today=None: WEEK)
    r = client.post(f"/api/v1/admin/briefs/generate?region={GBR}", headers={"X-Admin-Token": admin_token})
    assert r.json()["iso_week"] == WEEK


# ---------------------------------------------------------------------------
# Status feeds
# ---------------------------------------------------------------------------
def test_briefs_are_feed_items(brief_client, admin_token, monkeypatch) -> None:
    client, *_ = brief_client
    client.post(f"/api/v1/admin/briefs/generate?week={WEEK}&region={GBR}", headers={"X-Admin-Token": admin_token})
    feed = client.get("/api/v1/feeds/status.json").json()
    ids = [i["id"] for i in feed["items"]]
    assert f"threshold-region-brief:{GBR}:{WEEK}" in ids
    item = next(i for i in feed["items"] if i["id"].startswith("threshold-region-brief:"))
    assert item["title"] == f"Great Barrier Reef: weekly brief {WEEK}"
    assert item["_threshold"]["type"] == "weekly_brief" and item["_threshold"]["method"] == "template"
    assert "url" not in item
    dates = [i["date_published"] for i in feed["items"]]
    assert dates == sorted(dates, reverse=True)

    assert not any(i["id"].startswith("threshold-region-brief:")
                   for i in client.get("/api/v1/feeds/status.json?briefs=false").json()["items"])
    assert not any(i["id"].startswith("threshold-region-brief:")
                   for i in client.get("/api/v1/feeds/status.json?region=baltic_sea").json()["items"])

    monkeypatch.setattr(svc.settings, "public_app_url", "https://app.example")
    root = ET.fromstring(client.get("/api/v1/feeds/status.rss").content)
    guids = [g.text for g in root.findall("channel/item/guid")]
    assert f"threshold-region-brief:{GBR}:{WEEK}" in guids
    brief_item = next(i for i in root.findall("channel/item") if i.findtext("guid").startswith("threshold-region-brief"))
    assert brief_item.findtext("link") == f"https://app.example/region/{GBR}"
    assert root.find("channel/{http://www.w3.org/2005/Atom}link") is not None
    assert client.get("/api/v1/feeds/status.json?limit=1").json()["items"].__len__() == 1


# ---------------------------------------------------------------------------
# Weekly brief email (opt-in)
# ---------------------------------------------------------------------------
def _subscribe(eng, sid, region, weekly, verified=1):
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO alert_subscriptions (id, region_id, channel, target, threshold, created_at, active,"
                " verify_token, verified, unsubscribe_token, link_base, weekly_brief) VALUES (:id, :r, 'email', :t, 7,"
                " '2026-12-01T00:00:00+00:00', :v, :vt, :v, :ut, 'https://api.example', :w)"
            ),
            {"id": sid, "r": region, "t": f"{sid}@example.org", "v": verified, "vt": "v" * 30 + sid,
             "ut": "u" * 30 + sid, "w": weekly},
        )


def _email_on(monkeypatch):
    from services import alerts

    sent = []
    monkeypatch.setattr(svc.settings, "briefs_email_enabled", True)
    monkeypatch.setattr(svc.settings, "alerts_send_enabled", True)
    monkeypatch.setattr(svc.settings, "alerts_public_api_url", "https://api.example")
    monkeypatch.setattr(alerts, "email_configured", lambda: True)
    monkeypatch.setattr(alerts, "send_email", lambda to, subject, body, headers=None: sent.append((to, subject, body, headers)))
    return sent


def test_brief_email_is_opt_in_and_sent_once(brief_client, admin_token, monkeypatch) -> None:
    client, eng, factory = brief_client
    with factory() as db:
        svc.ensure_tables(db)
    _subscribe(eng, "optin", GBR, 1)
    _subscribe(eng, "everything", "all", 1)
    _subscribe(eng, "optout", GBR, 0)
    _subscribe(eng, "unverified", GBR, 1, verified=0)
    h = {"X-Admin-Token": admin_token}

    # Server switch off (the default): nothing is sent, nothing is logged.
    off = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}", headers=h).json()["email"]
    assert off == {"enabled": False, "sent": 0, "failed": 0, "would_send": 2, "already_sent": 0}

    sent = _email_on(monkeypatch)
    on = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}", headers=h).json()["email"]
    assert on["sent"] == 2 and on["would_send"] == 0
    by_to = {to: (subject, body, headers) for to, subject, body, headers in sent}
    assert set(by_to) == {"optin@example.org", "everything@example.org"}
    subject, body, headers = by_to["optin@example.org"]
    assert subject == f"THRESHOLD weekly brief {WEEK}: Great Barrier Reef"
    assert "6.42 of 10 (high)" in body and "https://example.org/a" in body
    stop = f"https://api.example/api/v1/briefs/email/stop/{'u' * 30}optin"
    assert stop in body and headers["List-Unsubscribe"] == f"<{stop}>"
    assert by_to["everything@example.org"][0].endswith("all regions")

    # Never twice for the same week.
    sent.clear()
    again = client.post(f"/api/v1/admin/briefs/generate?week={WEEK}", headers=h).json()["email"]
    assert again["sent"] == 0 and again["already_sent"] == 2 and sent == []

    # The stop link turns only the brief off.
    page = client.get(f"/api/v1/briefs/email/stop/{'u' * 30}optin")
    assert page.status_code == 200 and "Weekly brief stopped" in page.text
    with eng.connect() as conn:
        row = conn.execute(text("SELECT weekly_brief, active FROM alert_subscriptions WHERE id = 'optin'")).fetchone()
    assert tuple(row) == (0, 1)
    assert client.post("/api/v1/briefs/email/stop/" + "x" * 30).status_code == 404


def test_subscribe_with_weekly_brief(brief_client, monkeypatch) -> None:
    from routers import alerts as alerts_router
    from services import alerts

    client, eng, _ = brief_client
    emails = []
    monkeypatch.setattr(alerts_router.svc, "send_verification_email",
                        lambda *a, **k: emails.append((a, k)))
    payload = {"region_id": GBR, "channel": "email", "target": "Brief@Example.org", "weekly_brief": True}
    monkeypatch.setattr(alerts, "email_configured", lambda: True)

    # Brief email off on the server: the flag is not stored.
    assert client.post("/api/v1/alerts/subscribe", json=payload).status_code == 200
    _email_on(monkeypatch)
    assert client.get("/api/v1/alerts/status").json()["weekly_brief_email_enabled"] is True
    assert client.post("/api/v1/alerts/subscribe", json={**payload, "threshold": 6}).status_code == 200
    with eng.connect() as conn:
        flags = dict(conn.execute(text(
            "SELECT threshold, weekly_brief FROM alert_subscriptions WHERE target = 'brief@example.org'")).fetchall())
    assert flags == {7.0: 0, 6.0: 1}
    assert [k["weekly_brief"] for _, k in emails] == [False, True]


# ---------------------------------------------------------------------------
# Fixture-ingested session database
# ---------------------------------------------------------------------------
def test_generate_from_ingested_data(client, admin_token) -> None:
    from database import engine

    with engine.connect() as conn:
        last = conn.execute(text(
            "SELECT MAX(date) FROM region_features WHERE threshold_proximity_score IS NOT NULL")).scalar()
    week = svc.week_of(date.fromisoformat(str(last)[:10]))
    try:
        r = client.post(f"/api/v1/admin/briefs/generate?week={week}", headers={"X-Admin-Token": admin_token})
        assert r.status_code == 200
        briefs = {e["region_id"]: e["brief"] for e in client.get("/api/v1/briefs/latest").json()}
        scored = [b for b in briefs.values() if b and any(f["id"] == "score" for f in b["facts"])]
        assert scored, "at least one region has a measured score that week"
        for b in briefs.values():
            fs = svc.FactSet(b["region_id"], b["region_name"], b["iso_week"], b["week_start"], b["week_end"],
                             [svc.Fact(**f) for f in b["facts"]], b["not_measured"])
            kept, dropped = svc.validate_sentences(b["sentences"], fs)
            assert dropped == [] and b["text"]
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM region_briefs"))
