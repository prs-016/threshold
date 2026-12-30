"""Weekly region briefs, built only from stored data.

For one ISO week (Monday to Sunday, UTC dates) and one region, ``collect_facts``
reads what the database holds: the daily threshold score and its change over
the week, Degree Heating Weeks, SST anomaly, CO2, chlorophyll, the funding
gap, open funding rounds, contributions recorded that week and the newest
GDELT headlines stored for the region that week. Each fact gets a short id
(``score``, ``dhw``, ``news1`` ...). A value that was not measured is not a
fact; its name goes in ``not_measured`` instead.

Writing:

- With GEMINI_API_KEY set, Gemini gets only those facts and must return
  sentences that each cite fact ids. ``validate_sentences`` then drops any
  sentence that cites no id or an id that was not given, and any sentence with
  a number that does not appear in the facts. If too little survives, or the
  call fails, the template is used.
- Without a key (or after a failure) ``template_sentences`` writes the brief
  from the facts with fixed wording.

``method`` is "gemini" or "template"; ``note`` says why the template was used
("no_gemini_key", "gemini_failed", "gemini_output_rejected").

Storage: one row per (region, ISO week) in ``region_briefs``. A stored week is
never rewritten unless the caller passes ``force=True``.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from sqlalchemy import text

from config import settings
from score_pipeline import _alert_from_score

logger = logging.getLogger(__name__)

METHOD_GEMINI = "gemini"
METHOD_TEMPLATE = "template"
NOTE_NO_KEY = "no_gemini_key"
NOTE_FAILED = "gemini_failed"
NOTE_REJECTED = "gemini_output_rejected"

TARGET_WORDS = (120, 180)
MAX_WORDS = 200
# A Gemini brief needs at least this much after validation, else the template is used.
MIN_GEMINI_SENTENCES = 3
MIN_GEMINI_WORDS = 60

_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")

BRIEF_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS region_briefs (
        region_id TEXT NOT NULL,
        iso_week TEXT NOT NULL,
        week_start TEXT NOT NULL,
        week_end TEXT NOT NULL,
        text TEXT NOT NULL,
        method TEXT NOT NULL,
        facts_json TEXT NOT NULL,
        sentences_json TEXT,
        model TEXT,
        note TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (region_id, iso_week)
    )
    """,
    # One row per weekly-brief email decision, so a week is never emailed twice.
    """
    CREATE TABLE IF NOT EXISTS brief_email_log (
        subscription_id TEXT NOT NULL,
        iso_week TEXT NOT NULL,
        status TEXT NOT NULL,
        detail TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (subscription_id, iso_week)
    )
    """,
)

_tables_lock = threading.Lock()
_tables_ready: set[tuple[int, str]] = set()


def ensure_tables(db: Any) -> None:
    """Create the brief tables and the alert_subscriptions.weekly_brief column once per engine."""
    bind = db.get_bind() if hasattr(db, "get_bind") else db
    key = (id(bind), str(bind.url))  # the URL too: a disposed engine's id can be reused
    if key in _tables_ready:
        return
    with _tables_lock:
        if key in _tables_ready:
            return
        from database import _ensure_column

        with bind.begin() as conn:
            for ddl in BRIEF_TABLES:
                conn.execute(text(ddl))
            has_alerts = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'alert_subscriptions'")
            ).fetchone() if bind.dialect.name == "sqlite" else True
            if has_alerts:
                _ensure_column(conn, "alert_subscriptions", "weekly_brief", "INTEGER NOT NULL DEFAULT 0")
        _tables_ready.add(key)


# ---------------------------------------------------------------------------
# ISO weeks
# ---------------------------------------------------------------------------
def parse_iso_week(value: str) -> tuple[int, int]:
    """"2026-W52" -> (2026, 52). Raises ValueError for anything else."""
    m = _WEEK_RE.match((value or "").strip())
    if not m:
        raise ValueError("week must look like 2026-W52")
    year, week = int(m.group(1)), int(m.group(2))
    try:
        date.fromisocalendar(year, week, 1)
    except ValueError as exc:
        raise ValueError(f"{value} is not a real ISO week") from exc
    return year, week


def week_label(year: int, week: int) -> str:
    return f"{year}-W{week:02d}"


def week_bounds(iso_week: str) -> tuple[date, date]:
    year, week = parse_iso_week(iso_week)
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def week_of(day: date) -> str:
    y, w, _ = day.isocalendar()
    return week_label(y, w)


def last_complete_week(today: Optional[date] = None) -> str:
    """The ISO week that ended on the most recent Sunday before ``today``."""
    today = today or datetime.now(timezone.utc).date()
    last_sunday = today - timedelta(days=today.isoweekday())
    return week_of(last_sunday)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------
@dataclass
class Fact:
    id: str
    label: str
    display: str
    value: Optional[float] = None
    date: Optional[str] = None
    source: Optional[str] = None
    url: Optional[str] = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class FactSet:
    region_id: str
    region_name: str
    iso_week: str
    week_start: str
    week_end: str
    facts: list[Fact] = field(default_factory=list)
    not_measured: list[str] = field(default_factory=list)

    def ids(self) -> set[str]:
        return {f.id for f in self.facts}

    def get(self, fact_id: str) -> Optional[Fact]:
        return next((f for f in self.facts if f.id == fact_id), None)

    def as_dict(self) -> dict:
        return {
            "region_id": self.region_id,
            "region_name": self.region_name,
            "iso_week": self.iso_week,
            "week_start": self.week_start,
            "week_end": self.week_end,
            "facts": [f.as_dict() for f in self.facts],
            "not_measured": list(self.not_measured),
        }


def _f(value: Any, digits: int) -> str:
    return f"{float(value):.{digits}f}"


def _signed(value: Any, digits: int) -> str:
    return f"{float(value):+.{digits}f}"


def _money(value: Any) -> str:
    v = float(value)
    return f"${v:,.0f}" if abs(v - round(v)) < 0.005 else f"${v:,.2f}"


def _clean_url(url: Any) -> Optional[str]:
    url = str(url or "").strip()
    return url if url.startswith(("https://", "http://")) and not any(c.isspace() for c in url) else None


def _latest_in_week(db, region_id: str, column: str, start: str, end: str) -> Optional[dict]:
    row = db.execute(
        text(
            f"SELECT substr(date, 1, 10) AS d, {column} AS v, source FROM region_features "
            f"WHERE region_id = :rid AND {column} IS NOT NULL AND substr(date, 1, 10) BETWEEN :s AND :e "
            "ORDER BY date DESC LIMIT 1"
        ),
        {"rid": region_id, "s": start, "e": end},
    ).fetchone()
    return dict(row._mapping) if row is not None else None


def collect_facts(db, region_id: str, iso_week: str, news_limit: Optional[int] = None) -> FactSet:
    """Read the stored facts for one region and ISO week. Raises LookupError for an unknown region."""
    region = db.execute(
        text("SELECT id, name, funding_gap FROM regions WHERE id = :rid"), {"rid": region_id}
    ).fetchone()
    if region is None:
        raise LookupError(region_id)
    start_d, end_d = week_bounds(iso_week)
    start, end = start_d.isoformat(), end_d.isoformat()
    fs = FactSet(region_id=region.id, region_name=region.name, iso_week=iso_week, week_start=start, week_end=end)
    fs.facts.append(Fact(id="week", label="Week", display=f"{iso_week} ({start} to {end})"))

    # Daily threshold score: the newest scored day in the week, and its change
    # from the last scored day of the 7 days before (else the week's first scored day).
    scored = [
        dict(r._mapping)
        for r in db.execute(
            text(
                "SELECT substr(date, 1, 10) AS d, threshold_proximity_score AS s FROM region_features "
                "WHERE region_id = :rid AND threshold_proximity_score IS NOT NULL "
                "AND substr(date, 1, 10) BETWEEN :s AND :e ORDER BY date"
            ),
            {"rid": region_id, "s": (start_d - timedelta(days=7)).isoformat(), "e": end},
        ).fetchall()
    ]
    in_week = [r for r in scored if r["d"] >= start]
    before = [r for r in scored if r["d"] < start]
    if in_week:
        last = in_week[-1]
        score = float(last["s"])
        fs.facts.append(Fact(
            id="score", label="Daily threshold score",
            display=f"{_f(score, 2)} of 10 ({_alert_from_score(score)}) on {last['d']}",
            value=round(score, 2), date=last["d"], source="region_features.threshold_proximity_score",
        ))
        base = before[-1] if before else (in_week[0] if len(in_week) > 1 else None)
        if base is not None:
            delta = round(score - float(base["s"]), 2)
            fs.facts.append(Fact(
                id="score_change", label="Score change",
                display=f"{_signed(delta, 2)} since {_f(base['s'], 2)} on {base['d']}",
                value=delta, date=last["d"], source="region_features.threshold_proximity_score",
            ))
    else:
        fs.not_measured.append("daily threshold score")

    row = _latest_in_week(db, region_id, "dhw_current", start, end)
    if row:
        fs.facts.append(Fact(id="dhw", label="Degree Heating Weeks", display=f"{_f(row['v'], 1)} °C-weeks on {row['d']}",
                             value=round(float(row["v"]), 1), date=row["d"], source=row.get("source") or "region_features"))
    else:
        fs.not_measured.append("Degree Heating Weeks")

    row = _latest_in_week(db, region_id, "sst_anomaly", start, end)
    if row:
        fs.facts.append(Fact(id="sst_anomaly", label="SST anomaly", display=f"{_signed(row['v'], 2)} °C on {row['d']}",
                             value=round(float(row["v"]), 2), date=row["d"], source=row.get("source") or "region_features"))
    else:
        fs.not_measured.append("SST anomaly")

    row = _latest_in_week(db, region_id, "co2_regional_ppm", start, end)
    if row is None:
        co2 = db.execute(
            text("SELECT date AS d, ppm AS v FROM co2_daily WHERE date BETWEEN :s AND :e ORDER BY date DESC LIMIT 1"),
            {"s": start, "e": end},
        ).fetchone()
        row = dict(co2._mapping) if co2 is not None else None
    if row:
        fs.facts.append(Fact(
            id="co2", label="Atmospheric CO2 (Mauna Loa, global background)",
            display=f"{_f(row['v'], 1)} ppm on {row['d']}", value=round(float(row["v"]), 1), date=row["d"],
            source="NOAA GML Mauna Loa daily mean",
        ))
    else:
        fs.not_measured.append("CO2")

    # Chlorophyll comes from monthly composites: the newest one on or before the
    # week's end, within OCEAN_SPARSE_WINDOW_DAYS.
    window_start = (end_d - timedelta(days=int(settings.ocean_sparse_window_days))).isoformat()
    chl = db.execute(
        text(
            "SELECT substr(date, 1, 10) AS d, chlorophyll_mg_m3 AS v, chlorophyll_anomaly AS a FROM region_features "
            "WHERE region_id = :rid AND chlorophyll_mg_m3 IS NOT NULL AND substr(date, 1, 10) BETWEEN :s AND :e "
            "ORDER BY date DESC LIMIT 1"
        ),
        {"rid": region_id, "s": window_start, "e": end},
    ).fetchone()
    if chl is not None:
        disp = f"{_f(chl.v, 2)} mg/m³ in the composite dated {chl.d}"
        if chl.a is not None:
            disp += f" (anomaly {_signed(chl.a, 2)} mg/m³)"
        fs.facts.append(Fact(id="chlorophyll", label="Chlorophyll-a", display=disp, value=round(float(chl.v), 2),
                             date=chl.d, source="NOAA CoastWatch ERDDAP"))
    else:
        fs.not_measured.append("chlorophyll")

    if region.funding_gap is not None:
        fs.facts.append(Fact(id="funding_gap", label="Funding gap", display=_money(region.funding_gap),
                             value=round(float(region.funding_gap), 2), source="regions.funding_gap"))
    else:
        fs.not_measured.append("funding gap")

    rounds = db.execute(
        text(
            "SELECT id, title, target_amount, raised_amount, deadline FROM funding_rounds "
            "WHERE region_id = :rid AND status = 'active' ORDER BY deadline, id"
        ),
        {"rid": region_id},
    ).fetchall()
    fs.facts.append(Fact(id="open_rounds", label="Open funding rounds", display=str(len(rounds)), value=len(rounds),
                         source="funding_rounds"))
    for i, r in enumerate(rounds[:3], start=1):
        title = " ".join(str(r.title or r.id).split())[:120]
        fs.facts.append(Fact(
            id=f"round{i}", label="Funding round",
            display=f"{title}: {_money(r.raised_amount)} raised of {_money(r.target_amount)}, deadline {str(r.deadline)[:10]}",
            value=round(float(r.raised_amount), 2), source="funding_rounds",
        ))

    # Contributions: THRESHOLD's own contribution records (tranche 0). A Solana
    # Pay transfer row sits beside its own record, so it is not counted twice.
    don = db.execute(
        text(
            "SELECT COUNT(*) AS n, COALESCE(SUM(st.amount_usdc), 0) AS total FROM solana_transactions st "
            "JOIN funding_rounds fr ON fr.id = st.round_id "
            "WHERE fr.region_id = :rid AND st.tranche = 0 AND (st.record_type IS NULL OR st.record_type != 'solana_pay') "
            "AND substr(st.timestamp, 1, 10) BETWEEN :s AND :e"
        ),
        {"rid": region_id, "s": start, "e": end},
    ).fetchone()
    n = int(don.n or 0)
    fs.facts.append(Fact(
        id="donations", label="Contributions recorded this week",
        display=f"{n} contribution{'s' if n != 1 else ''} totalling {_money(don.total or 0)}",
        value=round(float(don.total or 0), 2), source="solana_transactions",
    ))

    limit = settings.briefs_news_limit if news_limit is None else news_limit
    news = db.execute(
        text(
            "SELECT title, source_org, date, url FROM news_reports WHERE region_id = :rid AND source_type = 'gdelt' "
            "AND substr(date, 1, 10) BETWEEN :s AND :e ORDER BY date DESC, id LIMIT :n"
        ),
        {"rid": region_id, "s": start, "e": end, "n": max(0, int(limit))},
    ).fetchall()
    for i, a in enumerate(news, start=1):
        title = " ".join(str(a.title).split())[:200]
        fs.facts.append(Fact(
            id=f"news{i}", label="GDELT headline", display=f'"{title}" ({a.source_org}, {str(a.date)[:10]})',
            date=str(a.date)[:10], source="GDELT DOC 2.0", url=_clean_url(a.url),
        ))
    if not news:
        fs.not_measured.append("GDELT headlines")
    return fs


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
# Unit and chemical names whose digits are not quantities.
_NON_QUANTITY = re.compile(r"(?i)\bCO2\b|\bm3\b|\bm\^3\b|\bPM2\.5\b|\bW(?=\d{2}\b)")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_BRACKET_CITE = re.compile(r"\s*\[[A-Za-z0-9_,\s]+\]")


def _numbers(text_: str) -> list[Decimal]:
    out = []
    for m in _NUMBER.finditer(_NON_QUANTITY.sub(" ", text_ or "")):
        token = m.group().rstrip(",").replace(",", "")
        try:
            out.append(Decimal(token).normalize())
        except InvalidOperation:
            continue
    return out


def allowed_numbers(fs: FactSet) -> set[Decimal]:
    allowed: set[Decimal] = set()
    for f in fs.facts:
        allowed.update(_numbers(f.display))
        allowed.update(_numbers(f.label))
        if f.value is not None:
            allowed.update(_numbers(f"{abs(float(f.value))}"))
    allowed.update(_numbers(fs.region_name))
    return allowed


def clean_sentence(text_: str) -> str:
    return " ".join(_BRACKET_CITE.sub("", str(text_ or "")).split())


def validate_sentences(raw: Iterable[Any], fs: FactSet) -> tuple[list[dict], list[dict]]:
    """Keep sentences that cite only given fact ids and use only numbers from the facts.

    Returns (kept, dropped); each dropped entry has the reason, not the text.
    """
    ids = fs.ids()
    allowed = allowed_numbers(fs)
    kept: list[dict] = []
    dropped: list[dict] = []
    for item in raw or []:
        if not isinstance(item, dict):
            dropped.append({"reason": "malformed"})
            continue
        sentence = clean_sentence(item.get("text"))
        cites = [str(c).strip() for c in (item.get("cites") or []) if str(c).strip()]
        if not sentence:
            dropped.append({"reason": "empty"})
        elif not cites:
            dropped.append({"reason": "no_citation"})
        elif any(c not in ids for c in cites):
            dropped.append({"reason": "unknown_citation"})
        elif "http://" in sentence or "https://" in sentence or "www." in sentence:
            dropped.append({"reason": "url_in_text"})
        elif any(n not in allowed for n in _numbers(sentence)):
            dropped.append({"reason": "number_not_in_facts"})
        else:
            kept.append({"text": sentence, "cites": list(dict.fromkeys(cites))})
    return kept, dropped


def word_count(sentences: list[dict]) -> int:
    return sum(len(s["text"].split()) for s in sentences)


def trim_to_max(sentences: list[dict], max_words: int = MAX_WORDS) -> list[dict]:
    out = list(sentences)
    while len(out) > 1 and word_count(out) > max_words:
        out.pop()
    return out


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------
def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def template_sentences(fs: FactSet) -> list[dict]:
    """Fixed wording from the facts. Every sentence cites the facts it uses."""
    g = fs.get
    out: list[dict] = []
    name = fs.region_name

    def add(sentence: str, *cites: str) -> None:
        out.append({"text": sentence, "cites": list(cites)})

    score, change = g("score"), g("score_change")
    if score:
        add(f"In {g('week').display}, the {name} daily threshold score was {score.display}.", "score", "week")
        if change:
            add(f"Over the week that is a change of {change.display}.", "score_change")
    else:
        add(f"No daily threshold score was stored for {name} in {fs.iso_week}.", "week")

    for fid, phrase in (
        ("dhw", "Degree Heating Weeks stood at {}"),
        ("sst_anomaly", "The sea surface temperature anomaly was {}"),
        ("co2", "Atmospheric CO2 at Mauna Loa, a global background value, was {}"),
        ("chlorophyll", "Chlorophyll-a was {}"),
    ):
        fact = g(fid)
        if fact:
            add(phrase.format(fact.display) + ".", fid)
    if fs.not_measured:
        missing = [m for m in fs.not_measured if m not in ("GDELT headlines", "daily threshold score")]
        if missing:
            add(f"No stored data this week for {_join(missing)}.", "week")

    gap = g("funding_gap")
    if gap:
        add(f"The region's funding gap is {gap.display}.", "funding_gap")
    rounds = g("open_rounds")
    round_facts = [f for f in fs.facts if f.id.startswith("round")]
    if rounds and round_facts:
        n = int(rounds.value or 0)
        add(f"One funding round is open: {round_facts[0].display}." if n == 1
            else f"{n} funding rounds are open, including {round_facts[0].display}.", "open_rounds", round_facts[0].id)
    elif rounds:
        add("No funding round is open for the region.", "open_rounds")
    don = g("donations")
    if don:
        add(f"THRESHOLD recorded {don.display} for the region's rounds this week.", "donations")

    news = [f for f in fs.facts if f.id.startswith("news")]
    if news:
        add(f"GDELT stored {len(news)} headline{'s' if len(news) != 1 else ''} for the region this week; "
            f"the newest is {news[0].display}.", news[0].id)
    else:
        add("No GDELT headlines were stored for the region this week.", "week")
    return out


# ---------------------------------------------------------------------------
# Writing and storing
# ---------------------------------------------------------------------------
@dataclass
class Brief:
    region_id: str
    iso_week: str
    text: str
    method: str
    sentences: list[dict]
    facts: FactSet
    model: Optional[str] = None
    note: Optional[str] = None
    dropped: int = 0


async def write_brief(fs: FactSet) -> Brief:
    """Gemini when configured and its output survives validation, else the template. Never raises."""
    from services import gemini_service

    note: Optional[str] = None
    dropped = 0
    if gemini_service.gemini_enabled():
        raw = None
        try:
            raw = await gemini_service.write_brief_sentences(fs.as_dict())
        except Exception as exc:  # the helper should not raise; be safe anyway
            logger.warning("Gemini brief failed for %s: %s", fs.region_id, type(exc).__name__)
        if raw is None:
            note = NOTE_FAILED
        else:
            kept, rejected = validate_sentences(raw, fs)
            dropped = len(rejected)
            kept = trim_to_max(kept)
            if len(kept) >= MIN_GEMINI_SENTENCES and word_count(kept) >= MIN_GEMINI_WORDS:
                return Brief(
                    region_id=fs.region_id, iso_week=fs.iso_week, text=" ".join(s["text"] for s in kept),
                    method=METHOD_GEMINI, sentences=kept, facts=fs, model=settings.gemini_model, dropped=dropped,
                )
            note = NOTE_REJECTED
    else:
        note = NOTE_NO_KEY
    sentences, _ = validate_sentences(template_sentences(fs), fs)
    return Brief(
        region_id=fs.region_id, iso_week=fs.iso_week, text=" ".join(s["text"] for s in sentences),
        method=METHOD_TEMPLATE, sentences=sentences, facts=fs, note=note, dropped=dropped,
    )


def store_brief(db, brief: Brief, created_at: Optional[str] = None) -> None:
    params = {
        "rid": brief.region_id, "wk": brief.iso_week, "ws": brief.facts.week_start, "we": brief.facts.week_end,
        "text": brief.text, "method": brief.method, "facts": json.dumps(brief.facts.as_dict(), ensure_ascii=False),
        "sent": json.dumps(brief.sentences, ensure_ascii=False), "model": brief.model,
        "note": brief.note if not brief.dropped else f"{brief.note + '; ' if brief.note else ''}dropped {brief.dropped} sentence(s)",
        "at": created_at or utc_now_iso(),
    }
    db.execute(
        text(
            "INSERT INTO region_briefs (region_id, iso_week, week_start, week_end, text, method, facts_json, "
            "sentences_json, model, note, created_at) VALUES (:rid, :wk, :ws, :we, :text, :method, :facts, :sent, "
            ":model, :note, :at) ON CONFLICT (region_id, iso_week) DO UPDATE SET week_start = excluded.week_start, "
            "week_end = excluded.week_end, text = excluded.text, method = excluded.method, "
            "facts_json = excluded.facts_json, sentences_json = excluded.sentences_json, model = excluded.model, "
            "note = excluded.note, created_at = excluded.created_at"
        ),
        params,
    )


def stored_weeks(db, iso_week: str) -> set[str]:
    return {r[0] for r in db.execute(
        text("SELECT region_id FROM region_briefs WHERE iso_week = :wk"), {"wk": iso_week}
    ).fetchall()}


async def generate_week(
    db, iso_week: str, *, force: bool = False, region_ids: Optional[list[str]] = None
) -> dict:
    """Write and store briefs for every region (or ``region_ids``) for one ISO week.

    Regions that already have a brief for the week are skipped unless ``force``.
    Raises LookupError for an unknown region id in ``region_ids``.
    """
    ensure_tables(db)
    parse_iso_week(iso_week)
    all_ids = [r[0] for r in db.execute(text("SELECT id FROM regions ORDER BY id")).fetchall()]
    if region_ids:
        unknown = [r for r in region_ids if r not in all_ids]
        if unknown:
            raise LookupError(", ".join(unknown))
        targets = [r for r in all_ids if r in set(region_ids)]
    else:
        targets = all_ids
    existing = stored_weeks(db, iso_week)
    generated, skipped = [], []
    for rid in targets:
        if rid in existing and not force:
            skipped.append(rid)
            continue
        fs = collect_facts(db, rid, iso_week)
        brief = await write_brief(fs)
        store_brief(db, brief)
        db.commit()
        generated.append({"region_id": rid, "method": brief.method, "note": brief.note, "words": len(brief.text.split())})
    return {"iso_week": iso_week, "generated": generated, "skipped": skipped, "force": force}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _row_to_brief(m: dict, region_name: Optional[str] = None) -> dict:
    facts = json.loads(m["facts_json"]) if m.get("facts_json") else {}
    sentences = json.loads(m["sentences_json"]) if m.get("sentences_json") else []
    return {
        "region_id": m["region_id"],
        "region_name": region_name or facts.get("region_name") or m["region_id"],
        "iso_week": m["iso_week"],
        "week_start": m["week_start"],
        "week_end": m["week_end"],
        "text": m["text"],
        "method": m["method"],
        "model": m.get("model"),
        "note": m.get("note"),
        "created_at": m["created_at"],
        "sentences": sentences,
        "facts": facts.get("facts", []),
        "not_measured": facts.get("not_measured", []),
    }


_SELECT = (
    "SELECT b.region_id, b.iso_week, b.week_start, b.week_end, b.text, b.method, b.facts_json, b.sentences_json, "
    "b.model, b.note, b.created_at, r.name AS region_name FROM region_briefs b LEFT JOIN regions r ON r.id = b.region_id"
)


def latest_for_region(db, region_id: str) -> Optional[dict]:
    ensure_tables(db)
    row = db.execute(
        text(f"{_SELECT} WHERE b.region_id = :rid ORDER BY b.iso_week DESC LIMIT 1"), {"rid": region_id}
    ).fetchone()
    return _row_to_brief(dict(row._mapping), row.region_name) if row is not None else None


def history_for_region(db, region_id: str, limit: int = 12) -> list[dict]:
    ensure_tables(db)
    rows = db.execute(
        text(f"{_SELECT} WHERE b.region_id = :rid ORDER BY b.iso_week DESC LIMIT :n"), {"rid": region_id, "n": limit}
    ).fetchall()
    return [_row_to_brief(dict(r._mapping), r.region_name) for r in rows]


def one_for_region(db, region_id: str, iso_week: str) -> Optional[dict]:
    ensure_tables(db)
    row = db.execute(
        text(f"{_SELECT} WHERE b.region_id = :rid AND b.iso_week = :wk"), {"rid": region_id, "wk": iso_week}
    ).fetchone()
    return _row_to_brief(dict(row._mapping), row.region_name) if row is not None else None


def latest_all(db) -> list[dict]:
    """Every region, with its newest brief or None."""
    ensure_tables(db)
    regions = db.execute(text("SELECT id, name FROM regions ORDER BY name")).fetchall()
    rows = db.execute(text(
        f"{_SELECT} WHERE b.iso_week = (SELECT MAX(b2.iso_week) FROM region_briefs b2 WHERE b2.region_id = b.region_id)"
    )).fetchall()
    by_region = {r.region_id: _row_to_brief(dict(r._mapping), r.region_name) for r in rows}
    return [{"region_id": r.id, "region_name": r.name, "brief": by_region.get(r.id)} for r in regions]


def feed_rows(db, region_id: Optional[str], limit: int) -> list[dict]:
    """Newest stored briefs for the status feeds."""
    ensure_tables(db)
    query = _SELECT
    params: dict[str, Any] = {"n": limit}
    if region_id:
        query += " WHERE b.region_id = :rid"
        params["rid"] = region_id
    query += " ORDER BY b.created_at DESC, b.region_id LIMIT :n"
    return [_row_to_brief(dict(r._mapping), r.region_name) for r in db.execute(text(query), params).fetchall()]


# ---------------------------------------------------------------------------
# Status feed items
# ---------------------------------------------------------------------------
def feed_guid(brief: dict) -> str:
    return f"threshold-region-brief:{brief['region_id']}:{brief['iso_week']}"


def feed_title(brief: dict) -> str:
    return f"{brief['region_name']}: weekly brief {brief['iso_week']}"


def feed_published(brief: dict) -> datetime:
    parsed = None
    try:
        parsed = datetime.fromisoformat(str(brief["created_at"]).replace("Z", "+00:00"))
    except ValueError:
        pass
    if parsed is None:
        d = date.fromisoformat(brief["week_end"])
        parsed = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def json_feed_item(brief: dict, region_url: Optional[str]) -> dict:
    item: dict[str, Any] = {
        "id": feed_guid(brief),
        "title": feed_title(brief),
        "content_text": brief["text"],
        "date_published": feed_published(brief).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "tags": [brief["region_id"], "weekly_brief"],
        "_threshold": {
            "type": "weekly_brief",
            "region_id": brief["region_id"],
            "iso_week": brief["iso_week"],
            "week_start": brief["week_start"],
            "week_end": brief["week_end"],
            "method": brief["method"],
        },
    }
    if region_url:
        item["url"] = region_url
    return item


def merge_json_items(items: list[dict], extra: list[dict], limit: int) -> list[dict]:
    return sorted(items + extra, key=lambda i: (i.get("date_published") or "", i["id"]), reverse=True)[:limit]


def merge_rss(body: bytes, briefs: list[dict], region_url, limit: int) -> bytes:
    """Add brief items to an RSS 2.0 document, newest first, keeping ``limit`` items."""
    from email.utils import format_datetime, parsedate_to_datetime
    from xml.etree import ElementTree as ET

    if not briefs:
        return body
    root = ET.fromstring(body)
    channel = root.find("channel")
    for b in briefs:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = feed_title(b)
        url = region_url(b["region_id"])
        if url:
            ET.SubElement(item, "link").text = url
        ET.SubElement(item, "description").text = b["text"]
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = feed_guid(b)
        ET.SubElement(item, "pubDate").text = format_datetime(feed_published(b).astimezone(timezone.utc), usegmt=True)
        ET.SubElement(item, "category").text = b["region_id"]
    items = channel.findall("item")

    def when(el) -> tuple:
        try:
            return (parsedate_to_datetime(el.findtext("pubDate") or ""), el.findtext("guid") or "")
        except (TypeError, ValueError):
            return (datetime.min.replace(tzinfo=timezone.utc), el.findtext("guid") or "")

    for el in items:
        channel.remove(el)
    for el in sorted(items, key=when, reverse=True)[:limit]:
        channel.append(el)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# ---------------------------------------------------------------------------
# Weekly brief email (opt-in, off by default)
# ---------------------------------------------------------------------------
def email_ready() -> bool:
    from services import alerts

    return bool(settings.briefs_email_enabled and settings.alerts_send_enabled and alerts.email_configured())


def stop_url(token: str) -> Optional[str]:
    base = (settings.alerts_public_api_url or "").rstrip("/")
    return f"{base}{settings.api_v1_str}/briefs/email/stop/{token}" if base else None


def brief_email(briefs: list[dict], sub: dict) -> tuple[str, str]:
    from services import alerts

    week = briefs[0]["iso_week"]
    lines: list[str] = []
    for b in briefs:
        lines += [f"{b['region_name']} ({b['iso_week']}, {b['week_start']} to {b['week_end']})", "", b["text"], ""]
        news = [f for f in b["facts"] if str(f.get("id", "")).startswith("news") and f.get("url")]
        if news:
            lines.append("Sources:")
            lines += [f"- {f['display']}: {f['url']}" for f in news]
            lines.append("")
        url = alerts.region_url(b["region_id"])
        if url:
            lines += [f"Region page: {url}", ""]
    method = "Gemini, from stored facts only" if all(b["method"] == METHOD_GEMINI for b in briefs) else (
        "a fixed template" if all(b["method"] == METHOD_TEMPLATE for b in briefs) else "Gemini or a fixed template"
    )
    lines.append(f"Written by {method}. Every figure comes from data THRESHOLD stored that week.")
    stop = stop_url(sub["unsubscribe_token"])
    if stop:
        lines.append(f"Stop the weekly brief (keeps your threshold alert): {stop}")
    base = alerts.link_base(sub)
    if base:
        lines.append(f"Unsubscribe from everything: {alerts.unsubscribe_url(base, sub['unsubscribe_token'])}")
    label = briefs[0]["region_name"] if len(briefs) == 1 else "all regions"
    return f"THRESHOLD weekly brief {week}: {label}", "\n".join(lines) + "\n"


def send_brief_emails(db, iso_week: str) -> dict:
    """Email the week's briefs to verified email subscribers who opted in. Never raises.

    Off unless BRIEFS_EMAIL_ENABLED=1, ALERTS_SEND_ENABLED=1 and SMTP is configured.
    Each subscription gets a week at most once (brief_email_log).
    """
    from services import alerts

    ensure_tables(db)
    summary = {"enabled": email_ready(), "sent": 0, "failed": 0, "would_send": 0, "already_sent": 0}
    subs = [dict(r._mapping) for r in db.execute(text(
        "SELECT id, region_id, target, unsubscribe_token, link_base FROM alert_subscriptions "
        "WHERE channel = 'email' AND verified = 1 AND active = 1 AND weekly_brief = 1"
    )).fetchall()]
    if not subs:
        return summary
    briefs = {b["region_id"]: b for b in (one_for_region(db, r[0], iso_week) for r in
              db.execute(text("SELECT id FROM regions ORDER BY name")).fetchall()) if b}
    logged = {r[0] for r in db.execute(
        text("SELECT subscription_id FROM brief_email_log WHERE iso_week = :wk"), {"wk": iso_week}
    ).fetchall()}
    for sub in subs:
        chosen = list(briefs.values()) if sub["region_id"] == alerts.ALL_REGIONS else (
            [briefs[sub["region_id"]]] if sub["region_id"] in briefs else []
        )
        if not chosen:
            continue
        if sub["id"] in logged:
            summary["already_sent"] += 1
            continue
        if not summary["enabled"]:
            summary["would_send"] += 1
            continue
        subject, body = brief_email(chosen, sub)
        headers = {}
        stop = stop_url(sub["unsubscribe_token"])
        if stop:
            headers = {"List-Unsubscribe": f"<{stop}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        status, detail = "sent", None
        try:
            alerts.send_email(sub["target"], subject, body, headers)
            summary["sent"] += 1
        except alerts.DeliveryError as exc:
            status, detail = "failed", str(exc)[:300]
            summary["failed"] += 1
            logger.warning("Weekly brief email to subscription %s failed: %s", sub["id"], exc)
        if status == "sent":
            db.execute(
                text("INSERT INTO brief_email_log (subscription_id, iso_week, status, detail, created_at) "
                     "VALUES (:sid, :wk, :st, :dt, :at) ON CONFLICT (subscription_id, iso_week) DO NOTHING"),
                {"sid": sub["id"], "wk": iso_week, "st": status, "dt": detail, "at": utc_now_iso()},
            )
    db.commit()
    return summary


def set_weekly_brief(db, subscription_id: str, on: bool) -> None:
    """Runs inside the caller's transaction (the column is added by database.init_db)."""
    db.execute(text("UPDATE alert_subscriptions SET weekly_brief = :on WHERE id = :id"),
               {"on": 1 if on else 0, "id": subscription_id})
