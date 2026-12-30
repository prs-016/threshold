"""Database writers shared by live ingestion and snapshot loading.

Each writer stores exactly what a source returned. Nothing is interpolated,
carried forward or defaulted: a value a source did not give stays NULL.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from score_pipeline import REGION_META

from . import crw as crw_mod
from .propublica import names_match


def _known(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("region_id") in REGION_META]


def write_crw(engine: Engine, station_rows: list[dict], fetched_at: str) -> int:
    rows = crw_mod.combine_stations(_known(station_rows))
    if not rows:
        return 0
    params = [
        {
            "rid": r["region_id"], "d": r["date"], "sst_c": r["sst_c"], "ssta": r["sst_anomaly"],
            "hs": r["hotspot"], "dhw": r["dhw"], "baa": r["baa"],
            "src": f"{crw_mod.SOURCE}:{r['stations']}", "ts": fetched_at,
        }
        for r in rows
    ]
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO region_features (region_id, date, sst_c, sst_anomaly, hotspot, dhw_current,
                    bleaching_alert_level, active_situation_reports, scientific_event_flag, source, fetched_at)
                VALUES (:rid, :d, :sst_c, :ssta, :hs, :dhw, :baa, NULL, 0, :src, :ts)
                ON CONFLICT (region_id, date) DO UPDATE SET
                    sst_c = excluded.sst_c, sst_anomaly = excluded.sst_anomaly, hotspot = excluded.hotspot,
                    dhw_current = excluded.dhw_current, bleaching_alert_level = excluded.bleaching_alert_level,
                    source = excluded.source, fetched_at = excluded.fetched_at
                """
            ),
            params,
        )
    return len(params)


def write_open_meteo(engine: Engine, rows: list[dict], fetched_at: str) -> int:
    """Raw SST only. Never overwrites a value that came from Coral Reef Watch."""
    rows = _known(rows)
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO region_features (region_id, date, sst_c, active_situation_reports, scientific_event_flag,
                    source, fetched_at)
                VALUES (:rid, :d, :sst_c, NULL, 0, 'open_meteo_marine', :ts)
                ON CONFLICT (region_id, date) DO UPDATE SET
                    sst_c = CASE WHEN region_features.source LIKE 'noaa_crw%' AND region_features.sst_c IS NOT NULL
                                 THEN region_features.sst_c ELSE excluded.sst_c END,
                    source = CASE WHEN region_features.source LIKE 'noaa_crw%'
                                  THEN region_features.source ELSE excluded.source END,
                    fetched_at = CASE WHEN region_features.source LIKE 'noaa_crw%'
                                      THEN region_features.fetched_at ELSE excluded.fetched_at END
                """
            ),
            [{"rid": r["region_id"], "d": r["date"], "sst_c": r["sst_c"], "ts": fetched_at} for r in rows],
        )
    return len(rows)


def write_chlorophyll(engine: Engine, rows: list[dict], fetched_at: str) -> int:
    """Raw chlorophyll (and its anomaly when the history allows) on the composite's own date.
    A row that already exists keeps its source; only the chlorophyll columns change."""
    rows = [r for r in _known(rows) if r.get("chlorophyll_mg_m3") is not None]
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO region_features (region_id, date, chlorophyll_mg_m3, chlorophyll_anomaly,
                    active_situation_reports, scientific_event_flag, source, fetched_at)
                VALUES (:rid, :d, :chl, :anom, NULL, 0, 'noaa_coastwatch_chl', :ts)
                ON CONFLICT (region_id, date) DO UPDATE SET
                    chlorophyll_mg_m3 = excluded.chlorophyll_mg_m3,
                    chlorophyll_anomaly = excluded.chlorophyll_anomaly
                """
            ),
            [
                {"rid": r["region_id"], "d": r["date"], "chl": r["chlorophyll_mg_m3"],
                 "anom": r.get("chlorophyll_anomaly"), "ts": fetched_at}
                for r in rows
            ],
        )
    return len(rows)


def write_calcofi(engine: Engine, rows: list[dict], fetched_at: str) -> int:
    """Cruise means on the cruise date only: o2_ml_l (also o2_current, which the
    score reads in ml/L), nitrate_umol_l and nitrate_anomaly (None without history)."""
    rows = [r for r in _known(rows) if r.get("o2_ml_l") is not None or r.get("nitrate_umol_l") is not None]
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO region_features (region_id, date, o2_ml_l, o2_current, nitrate_umol_l, nitrate_anomaly,
                    active_situation_reports, scientific_event_flag, source, fetched_at)
                VALUES (:rid, :d, :o2, :o2, :no3, :anom, NULL, 0, 'calcofi_bottle', :ts)
                ON CONFLICT (region_id, date) DO UPDATE SET
                    o2_ml_l = excluded.o2_ml_l, o2_current = excluded.o2_current,
                    nitrate_umol_l = excluded.nitrate_umol_l, nitrate_anomaly = excluded.nitrate_anomaly
                """
            ),
            [
                {"rid": r["region_id"], "d": r["date"], "o2": r.get("o2_ml_l"), "no3": r.get("nitrate_umol_l"),
                 "anom": r.get("nitrate_anomaly"), "ts": fetched_at}
                for r in rows
            ],
        )
    return len(rows)


def write_co2(engine: Engine, rows: list[dict], fetched_at: str) -> int:
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO co2_daily (date, ppm, source, fetched_at) VALUES (:d, :ppm, 'noaa_gml_co2_mlo', :ts)
                ON CONFLICT (date) DO UPDATE SET ppm = excluded.ppm, source = excluded.source,
                    fetched_at = excluded.fetched_at
                """
            ),
            [{"d": r["date"], "ppm": r["ppm"], "ts": fetched_at} for r in rows],
        )
    return len(rows)


def write_gdelt_daily(engine: Engine, rows: list[dict], fetched_at: str) -> int:
    rows = _known(rows)
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO gdelt_daily (region_id, date, article_count, total_articles, volume_intensity,
                    avg_tone, source, fetched_at)
                VALUES (:rid, :d, :n, :total, :vol, :tone, 'gdelt_doc_2', :ts)
                ON CONFLICT (region_id, date) DO UPDATE SET
                    article_count = COALESCE(excluded.article_count, gdelt_daily.article_count),
                    total_articles = COALESCE(excluded.total_articles, gdelt_daily.total_articles),
                    volume_intensity = COALESCE(excluded.volume_intensity, gdelt_daily.volume_intensity),
                    avg_tone = COALESCE(excluded.avg_tone, gdelt_daily.avg_tone),
                    source = excluded.source, fetched_at = excluded.fetched_at
                """
            ),
            [
                {
                    "rid": r["region_id"], "d": r["date"], "n": r.get("article_count"),
                    "total": r.get("total_articles"), "vol": r.get("volume_intensity"),
                    "tone": r.get("avg_tone"), "ts": fetched_at,
                }
                for r in rows
            ],
        )
    return len(rows)


def write_articles(engine: Engine, articles: list[dict], fetched_at: str) -> int:
    """Real headlines from GDELT. No summary or urgency is made up: both stay NULL."""
    articles = _known(articles)
    if not articles:
        return 0
    with engine.begin() as conn:
        result = conn.execute(
            text(
                """
                INSERT INTO news_reports (id, region_id, title, source_type, source_org, date, body_summary, url,
                    urgency_score, disaster_type, fetched_at)
                VALUES (:id, :rid, :title, 'gdelt', :org, :d, NULL, :url, NULL, :threat, :ts)
                ON CONFLICT (id) DO NOTHING
                """
            ),
            [
                {
                    "id": a["id"], "rid": a["region_id"], "title": a["title"], "org": a["domain"],
                    "d": a["date"], "url": a["url"], "threat": REGION_META[a["region_id"]]["threat"],
                    "ts": fetched_at,
                }
                for a in articles
            ],
        )
    return result.rowcount if result.rowcount and result.rowcount > 0 else len(articles)


def write_charity_verification(engine: Engine, results: list[dict], fetched_at: str) -> tuple[int, list[str]]:
    """Mark registry charities verified when ProPublica knows the EIN and the
    IRS name matches ours. Returns (verified count, problems)."""
    verified, problems = 0, []
    with engine.begin() as conn:
        names = dict(conn.execute(text("SELECT ein, name FROM charity_registry")).fetchall())
        for res in results:
            ein = res["ein"]
            if ein not in names:
                continue
            error = None
            if res.get("not_found"):
                error = "EIN not found in ProPublica Nonprofit Explorer"
            elif not res.get("verified_name") or not names_match(names[ein], res["verified_name"]):
                error = f"IRS name {res.get('verified_name')!r} does not match {names[ein]!r}"
            ok = error is None
            verified += int(ok)
            if error:
                problems.append(f"{ein}: {error}")
            conn.execute(
                text(
                    """
                    UPDATE charity_registry SET verified = :ok, verified_name = :vname, city = :city, state = :state,
                        ruling_year = :ry, latest_revenue = :rev, latest_revenue_year = :revy,
                        subsection_code = :sub, verification_error = :err, source = 'propublica_nonprofits',
                        fetched_at = :ts
                    WHERE ein = :ein
                    """
                ),
                {
                    "ok": 1 if ok else 0, "vname": res.get("verified_name"), "city": res.get("city"),
                    "state": res.get("state"), "ry": res.get("ruling_year"), "rev": res.get("latest_revenue"),
                    "revy": res.get("latest_revenue_year"), "sub": res.get("subsection_code"), "err": error,
                    "ts": fetched_at, "ein": ein,
                },
            )
    return verified, problems
