"""Data fingerprints: proof that stored readings were not edited after they were fetched.

After each ingestion run (ingest/runner.py) the readings that run stored are
read back from the database, grouped by source and region, written in a
canonical text form, hashed with SHA-256 and put in a Merkle tree. Each
group's root is stored in ``data_attestations``. The roots are then combined
into one run root, which is written to Solana devnet in an SPL Memo when a
devnet signer is configured (``data_attestation_runs.tx_signature``).

Anyone can redo every step from the public API (see docs/verification.rst and
scripts/verify_data.py). The rules, exactly:

Canonical row (version 1)
    A JSON object with no whitespace, keys sorted by code point, built by hand:

    - ``source`` (attestation source label), ``region_id`` and ``date``
      (YYYY-MM-DD) as JSON strings. These only ever hold ``[A-Za-z0-9_.:-]``.
    - every value column of that source (see ``SPECS``) as a bare number with
      exactly 6 digits after the point, rounded half to even from the exact
      binary value of the stored float (``-0.000000`` is written
      ``0.000000``), or ``null`` when the value is missing or not finite.

    Example: ``{"date":"2026-11-01","dhw_current":1.100000,...,"source":"noaa_crw"}``

Merkle tree
    - leaf    = SHA-256(0x00 || UTF-8 canonical row)
    - node    = SHA-256(0x01 || left || right)
    - leaves are ordered by date; each level pairs neighbours left to right and
      a last node without a partner moves up unchanged (it is never duplicated).
    - proof   = list of ``{"side": "left"|"right", "hash": hex}`` from the leaf
      up; a level where the node had no partner adds no step.

Run root
    - run leaf = SHA-256(0x02 || UTF-8 canonical summary), where the summary is
      ``{"region_id":...,"root":<hex>,"row_count":<int>,"source":...}`` (same
      rules as a row; row_count is a plain integer).
    - run leaves are ordered by (source, region_id) and combined with the same
      node rule. The 0x00 / 0x01 / 0x02 prefixes keep rows, nodes and run
      leaves from ever hashing to the same value (domain separation).

Devnet memo (JSON, keys sorted, no whitespace)
    ``{"app":"threshold","attestations":N,"fetched_at":...,"kind":"data_attestation",
    "rows":M,"run_id":...,"run_root":<hex>,"v":1}``
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Any, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

CANON_VERSION = 1
FLOAT_DECIMALS = 6
_QUANTUM = Decimal(1).scaleb(-FLOAT_DECIMALS)
_WIDE = Context(prec=400)
LEAF_PREFIX = b"\x00"
NODE_PREFIX = b"\x01"
RUN_LEAF_PREFIX = b"\x02"
GLOBAL_REGION = "global"
MEMO_KIND = "data_attestation"
MAX_PROOF_STEPS = 64

STATUS_ON_CHAIN = "submitted_on_chain"
STATUS_NOT_ON_CHAIN = "not_on_chain"
STATUS_RPC_FAILED = "rpc_failed"

_SAFE_TEXT = re.compile(r"^[A-Za-z0-9_.:\-]{1,128}$")


@dataclass(frozen=True)
class AttestSpec:
    """Which stored readings one source owns."""

    source: str
    table: str
    columns: tuple[str, ...]
    regional: bool = True       # False: one global series (region "global")
    where: str = ""             # extra SQL condition selecting this source's rows
    same_run: bool = False      # also require fetched_at = the run's fetched_at


# Labels match ingest/<module>.SOURCE and the data_sources rows.
SPECS: dict[str, AttestSpec] = {
    "noaa_crw": AttestSpec(
        "noaa_crw", "region_features",
        ("sst_c", "sst_anomaly", "hotspot", "dhw_current", "bleaching_alert_level"),
        where="source LIKE 'noaa_crw%'", same_run=True,
    ),
    "open_meteo_marine": AttestSpec(
        "open_meteo_marine", "region_features", ("sst_c",),
        where="source = 'open_meteo_marine'", same_run=True,
    ),
    "noaa_coastwatch_chl": AttestSpec(
        "noaa_coastwatch_chl", "region_features", ("chlorophyll_mg_m3", "chlorophyll_anomaly"),
        where="chlorophyll_mg_m3 IS NOT NULL",
    ),
    "calcofi_bottle": AttestSpec(
        "calcofi_bottle", "region_features", ("o2_ml_l", "nitrate_umol_l", "nitrate_anomaly"),
        where="(o2_ml_l IS NOT NULL OR nitrate_umol_l IS NOT NULL)",
    ),
    "noaa_gml_co2": AttestSpec("noaa_gml_co2", "co2_daily", ("ppm",), regional=False, same_run=True),
    "gdelt_doc": AttestSpec(
        "gdelt_doc", "gdelt_daily", ("article_count", "total_articles", "volume_intensity", "avg_tone"),
        same_run=True,
    ),
}


# ---------------------------------------------------------------------------
# Canonical form and hashing
# ---------------------------------------------------------------------------
def format_number(value: Any) -> str:
    """Fixed 6-decimal text, half-even from the exact binary value; null when missing."""
    if value is None or isinstance(value, bool):
        return "null"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "null"
    if not math.isfinite(num):
        return "null"
    # A wide context: the default 28 digits would raise for |value| >= 1e22 (doubles reach ~1.8e308).
    out = format(Decimal(num).quantize(_QUANTUM, rounding=ROUND_HALF_EVEN, context=_WIDE), "f")
    if out.startswith("-") and set(out[1:]) <= {"0", "."}:
        out = out[1:]
    return out


def _text(value: Any) -> str:
    s = str(value)
    if not _SAFE_TEXT.match(s):
        raise ValueError(f"unsupported characters in canonical text field: {s!r}")
    return json.dumps(s)


def canonical_row(source: str, region_id: str, day: str, values: dict, columns: Iterable[str]) -> str:
    fields = {"source": _text(source), "region_id": _text(region_id), "date": _text(str(day)[:10])}
    for col in columns:
        if col in fields:
            raise ValueError(f"column name clashes with a key field: {col}")
        fields[col] = format_number(values.get(col))
    return "{" + ",".join(f"{json.dumps(k)}:{fields[k]}" for k in sorted(fields)) + "}"


def canonical_for(source: str, region_id: str, day: str, values: dict) -> str:
    return canonical_row(source, region_id, day, values, SPECS[source].columns)


def canonical_summary(source: str, region_id: str, root: str, row_count: int) -> str:
    fields = {
        "source": _text(source), "region_id": _text(region_id),
        "root": _text(root), "row_count": str(int(row_count)),
    }
    return "{" + ",".join(f"{json.dumps(k)}:{fields[k]}" for k in sorted(fields)) + "}"


def _sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def leaf_hash(canonical: str) -> bytes:
    return _sha(LEAF_PREFIX + canonical.encode("utf-8"))


def run_leaf_hash(summary: str) -> bytes:
    return _sha(RUN_LEAF_PREFIX + summary.encode("utf-8"))


def node_hash(left: bytes, right: bytes) -> bytes:
    return _sha(NODE_PREFIX + left + right)


def merkle_levels(leaves: list[bytes]) -> list[list[bytes]]:
    if not leaves:
        raise ValueError("a Merkle tree needs at least one leaf")
    levels = [list(leaves)]
    while len(levels[-1]) > 1:
        cur = levels[-1]
        nxt = [node_hash(cur[i], cur[i + 1]) for i in range(0, len(cur) - 1, 2)]
        if len(cur) % 2:
            nxt.append(cur[-1])  # carried up unchanged, never duplicated
        levels.append(nxt)
    return levels


def merkle_root(leaves: list[bytes]) -> bytes:
    return merkle_levels(leaves)[-1][0]


def merkle_proof(leaves: list[bytes], index: int) -> list[dict]:
    if not 0 <= index < len(leaves):
        raise IndexError(index)
    path = []
    for level in merkle_levels(leaves)[:-1]:
        if index % 2 == 1:
            path.append({"side": "left", "hash": level[index - 1].hex()})
        elif index + 1 < len(level):
            path.append({"side": "right", "hash": level[index + 1].hex()})
        index //= 2
    return path


def _hex32(value: Any) -> bytes:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("expected a 64-character hex SHA-256 hash")
    return bytes.fromhex(value)


def root_from_proof(leaf: bytes, proof: list[dict]) -> bytes:
    if not isinstance(proof, list) or len(proof) > MAX_PROOF_STEPS:
        raise ValueError(f"proof must be a list of at most {MAX_PROOF_STEPS} steps")
    h = leaf
    for step in proof:
        if not isinstance(step, dict) or step.get("side") not in ("left", "right"):
            raise ValueError('each proof step needs side "left" or "right" and a hash')
        sib = _hex32(step.get("hash"))
        h = node_hash(sib, h) if step["side"] == "left" else node_hash(h, sib)
    return h


def run_root_from(attestations: list[dict]) -> bytes:
    """Run root from rows with source, region_id, root and row_count."""
    ordered = sorted(attestations, key=lambda a: (a["source"], a["region_id"]))
    return merkle_root([run_leaf_hash(canonical_summary(a["source"], a["region_id"], a["root"], a["row_count"]))
                        for a in ordered])


def build_memo(run_id: str, run_root: str, fetched_at: str, attestations: int, rows: int) -> str:
    record = {
        "app": "threshold", "v": 1, "kind": MEMO_KIND, "run_id": run_id, "run_root": run_root,
        "fetched_at": fetched_at, "attestations": int(attestations), "rows": int(rows),
    }
    return json.dumps(record, separators=(",", ":"), sort_keys=True)


# ---------------------------------------------------------------------------
# Which rows a run stored, read back from the database
# ---------------------------------------------------------------------------
def _run_keys(data: Any) -> dict[str, set[tuple[str, str]]]:
    """(region_id, date) keys each source handed to the store in this run."""
    def regional(rows: list[dict]) -> set[tuple[str, str]]:
        return {(r["region_id"], str(r["date"])[:10]) for r in rows if r.get("region_id") and r.get("date")}

    attempted = getattr(data, "attempted", set())
    keys: dict[str, set[tuple[str, str]]] = {}
    pairs = {
        "noaa_crw": getattr(data, "crw", []),
        "open_meteo_marine": getattr(data, "open_meteo", []),
        "noaa_coastwatch_chl": getattr(data, "chlorophyll", []),
        "calcofi_bottle": getattr(data, "calcofi", []),
        "gdelt_doc": getattr(data, "gdelt_daily", []),
    }
    for source, rows in pairs.items():
        if source in attempted:
            keys[source] = regional(rows)
    if "noaa_gml_co2" in attempted:
        keys["noaa_gml_co2"] = {(GLOBAL_REGION, str(r["date"])[:10]) for r in getattr(data, "co2", []) if r.get("date")}
    return keys


def _read_rows(conn, spec: AttestSpec, region_id: str, dates: set[str], fetched_at: str) -> list[dict]:
    if not dates:
        return []
    cols = ", ".join(spec.columns)
    conds = ["date >= :lo", "date <= :hi"]
    params: dict[str, Any] = {"lo": min(dates), "hi": max(dates)}
    if spec.regional:
        conds.append("region_id = :rid")
        params["rid"] = region_id
    if spec.where:
        conds.append(spec.where)
    if spec.same_run:
        conds.append("fetched_at = :ts")
        params["ts"] = fetched_at
    rows = conn.execute(
        text(f"SELECT date, {cols} FROM {spec.table} WHERE {' AND '.join(conds)} ORDER BY date"), params
    ).fetchall()
    out = []
    for r in rows:
        m = dict(r._mapping)
        day = str(m.pop("date"))[:10]
        if day in dates:
            out.append({"date": day, **m})
    return out


def fetch_urls(source: str, region_id: str) -> list[str]:
    """The request URLs the source module builds for this region (same builders as ingest)."""
    import httpx

    from ingest import calcofi, chlorophyll, co2, crw, gdelt, open_meteo
    from ingest.config import GDELT_QUERIES, MARINE_POINTS, crw_stations

    try:
        if source == "noaa_crw":
            return [crw.station_url(s) for s in crw_stations().get(region_id, [])]
        if source == "open_meteo_marine" and region_id in MARINE_POINTS:
            lat, lon = MARINE_POINTS[region_id]
            return [str(httpx.URL(open_meteo.OPEN_METEO_URL, params=open_meteo.request_params(lat, lon)))]
        if source == "noaa_coastwatch_chl" and region_id in MARINE_POINTS:
            return [chlorophyll.request_url(*MARINE_POINTS[region_id])]
        if source == "calcofi_bottle":
            return [calcofi.request_url(region_id)]
        if source == "noaa_gml_co2":
            return [co2.GML_CO2_DAILY_URL]
        if source == "gdelt_doc" and region_id in GDELT_QUERIES:
            return [str(httpx.URL(gdelt.GDELT_DOC_URL, params=gdelt.request_params(GDELT_QUERIES[region_id], mode)))
                    for mode in gdelt.TIMELINE_MODES]
    except Exception as exc:  # a URL is provenance, never a reason to fail
        logger.debug("fetch_urls(%s, %s) failed: %s", source, region_id, exc)
    return []


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def attest_run(engine: Engine, data: Any, solana: Any = None) -> dict:
    """Fingerprint what this run stored, then anchor the run root on devnet when possible."""
    from config import settings

    fetched_at = data.fetched_at
    run_id = f"dr_{uuid.uuid4().hex[:16]}"
    groups: list[dict] = []
    with engine.connect() as conn:
        for source, keys in sorted(_run_keys(data).items()):
            spec = SPECS[source]
            by_region: dict[str, set[str]] = {}
            for region_id, day in keys:
                by_region.setdefault(region_id, set()).add(day)
            for region_id in sorted(by_region):
                rows = _read_rows(conn, spec, region_id, by_region[region_id], fetched_at)
                if not rows:
                    continue
                canon = [canonical_row(source, region_id, r["date"], r, spec.columns) for r in rows]
                root = merkle_root([leaf_hash(c) for c in canon]).hex()
                groups.append({
                    "id": f"{run_id}.{source}.{region_id}", "source": source, "region_id": region_id,
                    "row_count": len(rows), "root": root, "date_from": rows[0]["date"], "date_to": rows[-1]["date"],
                    "dates": [r["date"] for r in rows], "canonical": canon,
                    "fetch_urls": fetch_urls(source, region_id),
                })
    if not groups:
        return {"run_id": None, "attestations": 0, "rows": 0, "status": "nothing_stored"}

    for g in groups:
        g["run_leaf"] = run_leaf_hash(canonical_summary(g["source"], g["region_id"], g["root"], g["row_count"])).hex()
    run_root = run_root_from(groups).hex()
    total_rows = sum(g["row_count"] for g in groups)
    memo = build_memo(run_id, run_root, fetched_at, len(groups), total_rows)

    status, signature, error = STATUS_NOT_ON_CHAIN, None, None
    if solana is None:
        from services.solana_service import solana_service as solana
    from services.solana_service import rpc_is_devnet_or_local

    if getattr(solana, "is_ready", False) and rpc_is_devnet_or_local(settings.solana_rpc_url):
        try:
            signature = solana._send_memo(memo)
            status = STATUS_ON_CHAIN
            logger.info("Data attestation run root on devnet: %s", signature)
        except Exception as exc:
            status, error = STATUS_RPC_FAILED, f"{type(exc).__name__}"[:200]
            logger.warning("Data attestation memo failed; stored as not on chain: %s", exc)

    created = _now()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO data_attestation_runs (run_id, fetched_at, created_at, run_root, attestation_count,
                    row_count, status, tx_signature, memo, error, canon_version)
                VALUES (:run_id, :fetched_at, :created, :root, :n, :rows, :status, :sig, :memo, :err, :v)
                """
            ),
            {"run_id": run_id, "fetched_at": fetched_at, "created": created, "root": run_root, "n": len(groups),
             "rows": total_rows, "status": status, "sig": signature, "memo": memo, "err": error, "v": CANON_VERSION},
        )
        conn.execute(
            text(
                """
                INSERT INTO data_attestations (id, run_id, source, region_id, row_count, root, run_leaf, fetched_at,
                    date_from, date_to, fetch_urls, canon_version, created_at)
                VALUES (:id, :run_id, :source, :region_id, :row_count, :root, :run_leaf, :fetched_at,
                    :date_from, :date_to, :urls, :v, :created)
                """
            ),
            [{**{k: g[k] for k in ("id", "source", "region_id", "row_count", "root", "run_leaf", "date_from", "date_to")},
              "run_id": run_id, "fetched_at": fetched_at, "urls": json.dumps(g["fetch_urls"]),
              "v": CANON_VERSION, "created": created} for g in groups],
        )
        conn.execute(
            text("INSERT INTO data_attestation_leaves (attestation_id, idx, date, canonical) VALUES (:a, :i, :d, :c)"),
            [{"a": g["id"], "i": i, "d": d, "c": c} for g in groups for i, (d, c) in enumerate(zip(g["dates"], g["canonical"]))],
        )
    pruned = prune_leaves(engine, settings.attestation_keep_leaf_runs)
    return {
        "run_id": run_id, "run_root": run_root, "attestations": len(groups), "rows": total_rows,
        "status": status, "tx_signature": signature, "leaf_runs_pruned": pruned,
    }


def attest_run_safely(engine: Engine, data: Any) -> dict:
    """attest_run that never raises (an ingestion run must not fail on its fingerprint)."""
    if engine.dialect.name == "snowflake":
        return {"status": "skipped"}
    try:
        return attest_run(engine, data)
    except Exception as exc:
        logger.error("Data attestation failed: %s", exc)
        return {"status": "error", "error": type(exc).__name__}


def prune_leaves(engine: Engine, keep_runs: int) -> int:
    """Keep the stored rows (needed for proofs) of the newest ``keep_runs`` runs; roots stay forever."""
    if keep_runs <= 0:
        return 0
    with engine.begin() as conn:
        ordered = [r[0] for r in conn.execute(
            text("SELECT run_id FROM data_attestation_runs ORDER BY created_at DESC, run_id DESC")
        ).fetchall()]
        old = ordered[int(keep_runs):]
        pruned = 0
        for run_id in old:
            res = conn.execute(
                text("DELETE FROM data_attestation_leaves WHERE attestation_id IN "
                     "(SELECT id FROM data_attestations WHERE run_id = :r)"),
                {"r": run_id},
            )
            if res.rowcount and res.rowcount > 0:
                pruned += 1
    return pruned


# ---------------------------------------------------------------------------
# Reading back, proofs, verification
# ---------------------------------------------------------------------------
def explorer_link(signature: Optional[str], status: Optional[str]) -> Optional[str]:
    from services.solana_service import explorer_url

    return explorer_url(signature, status == STATUS_ON_CHAIN)


def run_dict(row) -> dict:
    m = dict(row._mapping)
    return {
        "run_id": m["run_id"], "fetched_at": m["fetched_at"], "created_at": m["created_at"],
        "run_root": m["run_root"], "attestation_count": m["attestation_count"], "row_count": m["row_count"],
        "status": m["status"], "on_chain": m["status"] == STATUS_ON_CHAIN, "tx_signature": m["tx_signature"],
        "explorer_url": explorer_link(m["tx_signature"], m["status"]), "memo": m["memo"],
        "canon_version": m["canon_version"],
    }


def attestation_dict(row) -> dict:
    m = dict(row._mapping)
    try:
        urls = json.loads(m.get("fetch_urls") or "[]")
    except ValueError:
        urls = []
    return {
        "id": m["id"], "run_id": m["run_id"], "source": m["source"], "region_id": m["region_id"],
        "row_count": m["row_count"], "root": m["root"], "run_leaf": m["run_leaf"], "fetched_at": m["fetched_at"],
        "date_from": m["date_from"], "date_to": m["date_to"], "fetch_urls": urls,
        "columns": list(SPECS[m["source"]].columns) if m["source"] in SPECS else [],
        "canon_version": m["canon_version"],
    }


RUN_COLUMNS = ("run_id, fetched_at, created_at, run_root, attestation_count, row_count, status, tx_signature, "
               "memo, canon_version")
ATT_COLUMNS = ("id, run_id, source, region_id, row_count, root, run_leaf, fetched_at, date_from, date_to, "
               "fetch_urls, canon_version")


def get_run(conn, run_id: Optional[str] = None) -> Optional[dict]:
    if run_id:
        row = conn.execute(text(f"SELECT {RUN_COLUMNS} FROM data_attestation_runs WHERE run_id = :r"), {"r": run_id}).fetchone()
    else:
        row = conn.execute(
            text(f"SELECT {RUN_COLUMNS} FROM data_attestation_runs ORDER BY created_at DESC, run_id DESC LIMIT 1")
        ).fetchone()
    return run_dict(row) if row is not None else None


def run_attestations(conn, run_id: str) -> list[dict]:
    rows = conn.execute(
        text(f"SELECT {ATT_COLUMNS} FROM data_attestations WHERE run_id = :r ORDER BY source, region_id"), {"r": run_id}
    ).fetchall()
    return [attestation_dict(r) for r in rows]


def run_root_bytes(engine_or_conn: Any = None, run_id: Optional[str] = None) -> Optional[bytes]:
    """The run root as 32 raw bytes (latest run by default), for data-triggered payouts.

    Returns None when no run has been attested (or the run id is unknown)."""
    if engine_or_conn is None:
        from database import engine as engine_or_conn  # type: ignore[no-redef]
    if isinstance(engine_or_conn, Engine):
        with engine_or_conn.connect() as conn:
            run = get_run(conn, run_id)
    else:
        run = get_run(engine_or_conn, run_id)
    if run is None or not run.get("run_root"):
        return None
    out = bytes.fromhex(run["run_root"])
    assert len(out) == 32
    return out


def _parse_values(canonical: str) -> dict:
    return json.loads(canonical)


def find_attestation_for(conn, source: str, region_id: str, day: str, run_id: Optional[str] = None) -> Optional[dict]:
    """The newest attestation (or the one in run_id) that holds this reading."""
    params = {"s": source, "r": region_id, "d": day}
    run_cond = ""
    if run_id:
        run_cond = "AND a.run_id = :run"
        params["run"] = run_id
    row = conn.execute(
        text(
            f"""
            SELECT {', '.join('a.' + c.strip() for c in ATT_COLUMNS.split(','))}
            FROM data_attestations a JOIN data_attestation_runs r ON r.run_id = a.run_id
            WHERE a.source = :s AND a.region_id = :r AND a.date_from <= :d AND a.date_to >= :d {run_cond}
            ORDER BY r.created_at DESC, r.run_id DESC LIMIT 1
            """
        ),
        params,
    ).fetchone()
    return attestation_dict(row) if row is not None else None


def current_values(conn, source: str, region_id: str, day: str) -> Optional[dict]:
    """The reading as stored right now (None when there is no row)."""
    spec = SPECS[source]
    conds, params = ["date = :d"], {"d": day}
    if spec.regional:
        conds.append("region_id = :r")
        params["r"] = region_id
    row = conn.execute(
        text(f"SELECT {', '.join(spec.columns)} FROM {spec.table} WHERE {' AND '.join(conds)} LIMIT 1"), params
    ).fetchone()
    if row is None:
        return None
    values = dict(row._mapping)
    if all(values.get(c) is None for c in spec.columns):
        return None
    return values


class ProofError(LookupError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def build_proof(conn, source: str, region_id: str, day: str, run_id: Optional[str] = None) -> dict:
    if source not in SPECS:
        raise ProofError(404, f"Unknown source. Known: {', '.join(sorted(SPECS))}")
    day = str(day)[:10]
    att = find_attestation_for(conn, source, region_id, day, run_id)
    if att is None:
        raise ProofError(404, "No attestation holds this reading")
    rows = conn.execute(
        text("SELECT idx, date, canonical FROM data_attestation_leaves WHERE attestation_id = :a ORDER BY idx"),
        {"a": att["id"]},
    ).fetchall()
    if not rows:
        raise ProofError(410, "The stored rows of this run were pruned (ATTESTATION_KEEP_LEAF_RUNS); its root is still listed")
    index = next((i for i, r in enumerate(rows) if str(r.date) == day), None)
    if index is None:
        raise ProofError(404, "This run did not store a reading for that date")
    canonical = rows[index].canonical
    leaves = [leaf_hash(r.canonical) for r in rows]
    proof = merkle_proof(leaves, index)
    if merkle_root(leaves).hex() != att["root"]:  # stored rows no longer match their own root
        raise ProofError(409, "Stored rows do not match the attestation root")
    run = get_run(conn, att["run_id"])
    run_atts = run_attestations(conn, att["run_id"])
    run_leaves = [bytes.fromhex(a["run_leaf"]) for a in run_atts]
    run_index = next(i for i, a in enumerate(run_atts) if a["id"] == att["id"])
    parsed = _parse_values(canonical)
    attested_values = {c: parsed.get(c) for c in SPECS[source].columns}
    now = current_values(conn, source, region_id, day)
    now_canonical = canonical_for(source, region_id, day, now) if now is not None else None
    return {
        "source": source, "region_id": region_id, "date": day, "columns": list(SPECS[source].columns),
        "canonical": canonical, "values": attested_values, "leaf": leaves[index].hex(), "leaf_index": index,
        "proof": proof, "root": att["root"], "attestation": att,
        "run_summary": canonical_summary(source, region_id, att["root"], att["row_count"]),
        "run_leaf": att["run_leaf"], "run_proof": merkle_proof(run_leaves, run_index), "run": run,
        "current_values": now, "current_matches": now_canonical == canonical if now_canonical is not None else False,
    }


def verify_submission(conn, payload: dict) -> dict:
    """Check a submitted row (or canonical text) and proof path against a root."""
    source = payload.get("source")
    canonical = payload.get("canonical")
    if payload.get("values") is not None:
        if source not in SPECS:
            raise ValueError(f"source must be one of {', '.join(sorted(SPECS))}")
        canonical = canonical_for(source, payload.get("region_id"), str(payload.get("date") or ""), payload["values"])
    if not isinstance(canonical, str) or not canonical or len(canonical) > 4096:
        raise ValueError("give values (with source, region_id, date) or canonical text")
    leaf = leaf_hash(canonical)
    computed = root_from_proof(leaf, payload.get("proof") or [])
    expected = payload.get("root")
    root_valid = expected is None or computed.hex() == str(expected).lower()
    # The same rows fetched again give the same root, so several runs can hold it.
    # Pick the newest one whose run root the submitted run proof reaches (or the newest).
    conds, params = ["a.root = :r"], {"r": computed.hex()}
    if payload.get("run_id"):
        conds.append("a.run_id = :run")
        params["run"] = payload["run_id"]
    matches = conn.execute(
        text(
            "SELECT a.id, a.run_id, a.source, a.region_id, a.row_count, a.root, r.run_root "
            "FROM data_attestations a JOIN data_attestation_runs r ON r.run_id = a.run_id "
            f"WHERE {' AND '.join(conds)} ORDER BY r.created_at DESC, r.run_id DESC LIMIT 50"
        ),
        params,
    ).fetchall()
    stored, run_computed = (matches[0] if matches else None), None
    if matches and payload.get("run_proof") is not None:
        for m in matches:
            summary = canonical_summary(m.source, m.region_id, m.root, m.row_count)
            reached = root_from_proof(run_leaf_hash(summary), payload["run_proof"]).hex()
            if reached == m.run_root:
                stored, run_computed = m, reached
                break
    out: dict[str, Any] = {
        "canonical": canonical, "leaf": leaf.hex(), "computed_root": computed.hex(),
        "root_matches": root_valid if expected is not None else None,
        "attestation_id": stored.id if stored is not None else None,
        "run_id": stored.run_id if stored is not None else None,
        "run_root_matches": None,
    }
    if stored is not None:
        run = get_run(conn, stored.run_id)
        if payload.get("run_proof") is not None:
            out["run_root_matches"] = run_computed is not None
        out["run_root"] = run["run_root"] if run else None
        out["on_chain"] = bool(run and run["on_chain"])
        out["explorer_url"] = run["explorer_url"] if run else None
    out["valid"] = bool(root_valid and stored is not None and out["run_root_matches"] is not False)
    return out


# ---------------------------------------------------------------------------
# Scores: which attestation run their inputs came from
# ---------------------------------------------------------------------------
SCORE_INPUT_SOURCES = ("noaa_crw", "open_meteo_marine", "noaa_coastwatch_chl", "calcofi_bottle", "gdelt_doc")


def record_score_runs(conn) -> None:
    """regions.attestation_run_id = newest run that attested this region's stored readings."""
    placeholders = ", ".join(f"'{s}'" for s in SCORE_INPUT_SOURCES)
    conn.execute(
        text(
            f"""
            UPDATE regions SET attestation_run_id = (
                SELECT a.run_id FROM data_attestations a JOIN data_attestation_runs r ON r.run_id = a.run_id
                WHERE a.region_id = regions.id AND a.source IN ({placeholders})
                ORDER BY r.created_at DESC, r.run_id DESC LIMIT 1
            )
            """
        )
    )


def score_attestation(conn, region_id: str) -> Optional[dict]:
    """Short reference for a region's score response, or None."""
    try:
        row = conn.execute(text("SELECT attestation_run_id FROM regions WHERE id = :r"), {"r": region_id}).fetchone()
    except Exception:
        return None
    if row is None or not row[0]:
        return None
    run = get_run(conn, row[0])
    if run is None:
        return None
    from config import settings

    return {
        "run_id": run["run_id"], "run_root": run["run_root"], "fetched_at": run["fetched_at"],
        "on_chain": run["on_chain"], "tx_signature": run["tx_signature"], "explorer_url": run["explorer_url"],
        "run_url": f"{settings.api_v1_str}/attestations/runs/{run['run_id']}",
    }
