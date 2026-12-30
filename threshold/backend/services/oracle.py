"""Parametric payouts: check each round's trigger against stored real data.

A trigger says "pay this tranche of devnet USDC to this NGO wallet when this
metric reaches this level in the round's region". It lives in two places:

- the ``round_triggers`` table (what the admin set, plus what happened), and
- once an admin sends it, a RoundTrigger account on the THRESHOLD program
  (``set_trigger``), whose PDA owns the escrow token account.

After every ingestion run :func:`run_oracle` looks at each trigger that has not
paid out yet, reads the latest stored value of its metric for the round's
region from ``region_features`` (real ingested data only, never a forecast),
and records one row in ``trigger_checks``:

- ``no_data``          no stored reading for that metric and region;
- ``before_trigger``   the latest reading predates the day the trigger was set;
- ``below_threshold``  the reading is under the threshold;
- ``would_release``    it crossed, but the release was not sent (``reason``
                       says why: not devnet, ORACLE_KEYPAIR unset, trigger not
                       on chain, escrow short, ...);
- ``released``         ``release_on_trigger`` was sent (``tx_signature``);
- ``already_released`` the chain says the tranche went out already;
- ``failed``           building or sending the transaction raised.

A release is only sent when SOLANA_RPC_URL's host is a devnet host (the same
hostname check solana_service uses, local validators excluded) and
ORACLE_KEYPAIR is set and matches the trigger's oracle authority.

The value sent on chain is the reading in fixed point (two decimals), its date
as the unix time of 00:00 UTC that day, and ``data_hash``: the SHA-256 of the
reading's canonical JSON (see :func:`reading_fingerprint`), so anyone can check
which stored row released the money.

Nothing here runs at import, and every RPC call goes through
solana_service._rpc (blocked in tests).
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.engine import Engine

from config import settings
from services import solana_service as sol

logger = logging.getLogger(__name__)

USDC_DECIMALS = 6
CHECK_HISTORY_LIMIT = 200

DECISION_NO_DATA = "no_data"
DECISION_BEFORE_TRIGGER = "before_trigger"
DECISION_BELOW = "below_threshold"
DECISION_WOULD_RELEASE = "would_release"
DECISION_RELEASED = "released"
DECISION_ALREADY_RELEASED = "already_released"
DECISION_FAILED = "failed"
# Sent but not yet seen on chain. The next run re-reads the trigger account and
# marks it released only once the program says so; a dropped transaction is
# simply sent again (the program refuses a second release).
DECISION_SENT = "sent"

TRIGGER_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS round_triggers (
        round_id TEXT NOT NULL,
        trigger_index INTEGER NOT NULL DEFAULT 0,
        metric TEXT NOT NULL,
        metric_id INTEGER NOT NULL,
        threshold REAL NOT NULL,
        threshold_fixed INTEGER NOT NULL,
        tranche_usdc REAL NOT NULL,
        tranche_base_units INTEGER NOT NULL,
        mint TEXT NOT NULL,
        ngo_wallet TEXT NOT NULL,
        ngo_name TEXT,
        oracle_authority TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        trigger_pda TEXT,
        set_tx TEXT,
        set_at TEXT,
        released INTEGER NOT NULL DEFAULT 0,
        release_tx TEXT,
        released_at TEXT,
        PRIMARY KEY (round_id, trigger_index)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trigger_checks (
        id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        trigger_index INTEGER NOT NULL,
        region_id TEXT,
        metric TEXT NOT NULL,
        observed_value REAL,
        observation_date TEXT,
        threshold REAL NOT NULL,
        decision TEXT NOT NULL,
        reason TEXT,
        tx_signature TEXT,
        data_hash TEXT,
        source TEXT,
        created_at TEXT NOT NULL
    )
    """,
)

_tables_ready: set[str] = set()
_tables_lock = threading.Lock()
_run_lock = threading.Lock()


def ensure_tables(engine: Engine) -> None:
    key = str(engine.url)
    if key in _tables_ready:
        return
    with _tables_lock:
        if key in _tables_ready:
            return
        with engine.begin() as conn:
            for ddl in TRIGGER_TABLES:
                conn.execute(text(ddl))
        _tables_ready.add(key)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tp():
    return sol.tp


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
def rpc_is_devnet(url: Optional[str]) -> bool:
    """solana_service's hostname check, without the local-validator allowance."""
    if not sol.rpc_is_devnet_or_local(url):
        return False
    try:
        host = (urlsplit(url or "https://api.devnet.solana.com").hostname or "").lower()
    except ValueError:
        return False
    return "devnet" in host


def oracle_keypair():
    """The ORACLE_KEYPAIR signer, or None when unset or unreadable."""
    raw = (settings.oracle_keypair or "").strip()
    if not raw or not sol.SOLANA_SDK_AVAILABLE:
        return None
    return sol.parse_keypair(raw)


def oracle_pubkey() -> Optional[str]:
    kp = oracle_keypair()
    return str(kp.pubkey()) if kp is not None else None


def mint_address() -> str:
    return settings.solana_usdc_mint


def usdc_to_base_units(amount: float) -> int:
    from decimal import ROUND_HALF_UP, Decimal

    units = int(Decimal(str(amount)).scaleb(USDC_DECIMALS).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if units <= 0:
        raise ValueError("tranche must be at least 0.000001 USDC")
    return units


def explorer_tx_url(signature: Optional[str]) -> Optional[str]:
    if not signature or signature.startswith("mock_"):
        return None
    return f"https://explorer.solana.com/tx/{signature}?cluster=devnet"


def explorer_address_url(address: Optional[str]) -> Optional[str]:
    return f"https://explorer.solana.com/address/{address}?cluster=devnet" if address else None


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------
def reading_fingerprint(reading: dict) -> str:
    """SHA-256 hex of the reading's canonical JSON:
    {"date","metric","region_id","source","value"} with sorted keys and no spaces."""
    body = {
        "date": reading["date"],
        "metric": reading["metric"],
        "region_id": reading["region_id"],
        "source": reading.get("source"),
        "value": reading["value"],
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def latest_reading(conn: Any, region_id: str, metric: str) -> Optional[dict]:
    """Newest stored, non-null value of the metric for the region, or None."""
    column = _tp().METRICS[metric][1]
    row = conn.execute(
        text(
            f"SELECT date, {column} AS value, source, fetched_at FROM region_features "
            f"WHERE region_id = :region AND {column} IS NOT NULL ORDER BY date DESC LIMIT 1"
        ),
        {"region": region_id},
    ).fetchone()
    if row is None:
        return None
    m = row._mapping
    reading = {
        "region_id": region_id,
        "metric": metric,
        "date": str(m["date"])[:10],
        "value": float(m["value"]),
        "source": m["source"],
        "fetched_at": m["fetched_at"],
    }
    reading["data_hash"] = reading_fingerprint(reading)
    return reading


def observation_unix(day: str) -> int:
    d = date.fromisoformat(day[:10])
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def _iso_unix(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


# ---------------------------------------------------------------------------
# Trigger records
# ---------------------------------------------------------------------------
def _row_to_trigger(row: Any) -> dict:
    t = dict(row._mapping)
    t["released"] = bool(t["released"])
    return t


def get_triggers(engine: Engine, round_id: Optional[str] = None) -> list[dict]:
    ensure_tables(engine)
    sql = "SELECT * FROM round_triggers"
    params: dict = {}
    if round_id is not None:
        sql += " WHERE round_id = :round_id"
        params["round_id"] = round_id
    sql += " ORDER BY round_id, trigger_index"
    with engine.connect() as conn:
        return [_row_to_trigger(r) for r in conn.execute(text(sql), params).fetchall()]


def get_trigger(engine: Engine, round_id: str, trigger_index: int) -> Optional[dict]:
    ensure_tables(engine)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM round_triggers WHERE round_id = :r AND trigger_index = :i"),
            {"r": round_id, "i": trigger_index},
        ).fetchone()
    return _row_to_trigger(row) if row else None


class TriggerLocked(Exception):
    """The trigger is on chain or paid out, so it can no longer change."""


def upsert_trigger(
    engine: Engine,
    *,
    round_id: str,
    trigger_index: int,
    metric: str,
    threshold: float,
    tranche_usdc: float,
    ngo_wallet: str,
    ngo_name: Optional[str],
    oracle_authority: Optional[str],
) -> dict:
    """Create or replace a trigger that is not yet on chain."""
    tp = _tp()
    existing = get_trigger(engine, round_id, trigger_index)
    if existing and (existing["set_tx"] or existing["released"]):
        raise TriggerLocked("this trigger is already on chain or released and cannot change")
    now = _now().isoformat()
    params = {
        "round_id": round_id,
        "trigger_index": trigger_index,
        "metric": metric,
        "metric_id": tp.METRICS[metric][0],
        "threshold": float(threshold),
        "threshold_fixed": tp.to_fixed_point(threshold),
        "tranche_usdc": float(tranche_usdc),
        "tranche_base_units": usdc_to_base_units(tranche_usdc),
        "mint": mint_address(),
        "ngo_wallet": ngo_wallet,
        "ngo_name": ngo_name,
        "oracle_authority": oracle_authority,
        "created_at": existing["created_at"] if existing else now,
        "updated_at": now,
    }
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM round_triggers WHERE round_id = :round_id AND trigger_index = :trigger_index"), params)
        conn.execute(
            text(
                """
                INSERT INTO round_triggers (
                    round_id, trigger_index, metric, metric_id, threshold, threshold_fixed,
                    tranche_usdc, tranche_base_units, mint, ngo_wallet, ngo_name, oracle_authority,
                    created_at, updated_at, released
                ) VALUES (
                    :round_id, :trigger_index, :metric, :metric_id, :threshold, :threshold_fixed,
                    :tranche_usdc, :tranche_base_units, :mint, :ngo_wallet, :ngo_name, :oracle_authority,
                    :created_at, :updated_at, 0
                )
                """
            ),
            params,
        )
    return get_trigger(engine, round_id, trigger_index)


def delete_trigger(engine: Engine, round_id: str, trigger_index: int) -> bool:
    existing = get_trigger(engine, round_id, trigger_index)
    if existing is None:
        return False
    if existing["set_tx"] or existing["released"]:
        raise TriggerLocked("this trigger is already on chain or released and cannot be removed")
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM round_triggers WHERE round_id = :r AND trigger_index = :i"),
            {"r": round_id, "i": trigger_index},
        )
    return True


def list_checks(engine: Engine, round_id: Optional[str] = None, limit: int = 50) -> list[dict]:
    ensure_tables(engine)
    limit = max(1, min(int(limit), CHECK_HISTORY_LIMIT))
    sql = "SELECT * FROM trigger_checks"
    params: dict = {"limit": limit}
    if round_id is not None:
        sql += " WHERE round_id = :round_id"
        params["round_id"] = round_id
    sql += " ORDER BY created_at DESC, id DESC LIMIT :limit"
    with engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(text(sql), params).fetchall()]
    for row in rows:
        row["explorer_url"] = explorer_tx_url(row.get("tx_signature"))
    return rows


def _record_check(engine: Engine, trigger: dict, region_id: Optional[str], reading: Optional[dict], decision: str,
                  reason: Optional[str] = None, tx_signature: Optional[str] = None) -> dict:
    row = {
        "id": f"chk_{uuid.uuid4().hex[:20]}",
        "round_id": trigger["round_id"],
        "trigger_index": trigger["trigger_index"],
        "region_id": region_id,
        "metric": trigger["metric"],
        "observed_value": reading["value"] if reading else None,
        "observation_date": reading["date"] if reading else None,
        "threshold": trigger["threshold"],
        "decision": decision,
        "reason": reason,
        "tx_signature": tx_signature,
        "data_hash": reading["data_hash"] if reading else None,
        "source": reading["source"] if reading else None,
        "created_at": _now().isoformat(),
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO trigger_checks (
                    id, round_id, trigger_index, region_id, metric, observed_value, observation_date,
                    threshold, decision, reason, tx_signature, data_hash, source, created_at
                ) VALUES (
                    :id, :round_id, :trigger_index, :region_id, :metric, :observed_value, :observation_date,
                    :threshold, :decision, :reason, :tx_signature, :data_hash, :source, :created_at
                )
                """
            ),
            row,
        )
    return {**row, "explorer_url": explorer_tx_url(tx_signature)}


def _mark_released(engine: Engine, trigger: dict, tx_signature: Optional[str]) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE round_triggers SET released = 1, release_tx = :tx, released_at = :at, updated_at = :at "
                "WHERE round_id = :r AND trigger_index = :i"
            ),
            {"tx": tx_signature, "at": _now().isoformat(), "r": trigger["round_id"], "i": trigger["trigger_index"]},
        )


def _mark_sent(engine: Engine, trigger: dict, tx_signature: str) -> None:
    """Keep the latest release signature without marking the trigger paid."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE round_triggers SET release_tx = :tx, updated_at = :at "
                "WHERE round_id = :r AND trigger_index = :i"
            ),
            {"tx": tx_signature, "at": _now().isoformat(), "r": trigger["round_id"], "i": trigger["trigger_index"]},
        )


# ---------------------------------------------------------------------------
# Chain helpers
# ---------------------------------------------------------------------------
def chain_addresses(round_id: str, trigger_index: int, mint: str, ngo_wallet: str) -> Optional[dict]:
    """Round PDA, trigger PDA, escrow and NGO token accounts, or None when the
    program id or round authority are not configured."""
    from services.impact_service import chain_config

    program_id, authority = chain_config()
    if program_id is None or authority is None:
        return None
    tp = _tp()
    mint_key = tp.parse_pubkey(mint)
    ngo_key = tp.parse_pubkey(ngo_wallet)
    if mint_key is None or ngo_key is None:
        return None
    round_address = tp.round_pda(program_id, authority, tp.to_u64_id(round_id))
    trigger_address = tp.trigger_pda(program_id, round_address, trigger_index)
    return {
        "program_id": program_id,
        "authority": authority,
        "round_pda": round_address,
        "trigger_pda": trigger_address,
        "escrow": tp.associated_token_address(trigger_address, mint_key),
        "ngo_token_account": tp.associated_token_address(ngo_key, mint_key),
        "mint": mint_key,
        "ngo_wallet": ngo_key,
    }


def _send_signed(keypair, instructions: list) -> str:
    """Sign with keypair (it pays the fee) and send through solana_service's RPC."""
    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    async def send(client):
        blockhash = (await client.get_latest_blockhash()).value.blockhash
        msg = MessageV0.try_compile(
            payer=keypair.pubkey(),
            instructions=instructions,
            address_lookup_table_accounts=[],
            recent_blockhash=blockhash,
        )
        tx = VersionedTransaction(msg, [keypair])
        return (await client.send_transaction(tx)).value

    return str(sol.solana_service._rpc(send))


def build_release_instructions(trigger: dict, addresses: dict, reading: dict, payer) -> list:
    """[create the NGO's USDC account if missing, release_on_trigger]."""
    tp = _tp()
    return [
        tp.create_ata_idempotent_ix(payer, addresses["ngo_wallet"], addresses["mint"]),
        tp.release_on_trigger_ix(
            addresses["program_id"],
            payer,
            addresses["round_pda"],
            trigger_index=int(trigger["trigger_index"]),
            observed_value=tp.to_fixed_point(reading["value"]),
            observation_date=observation_unix(reading["date"]),
            data_hash=bytes.fromhex(reading["data_hash"]),
            mint=addresses["mint"],
            ngo_wallet=addresses["ngo_wallet"],
        ),
    ]


def send_set_trigger(engine: Engine, round_id: str, trigger_index: int) -> dict:
    """set_trigger for a stored trigger, signed by the round authority (SOLANA_KEYPAIR).
    Idempotent: an existing RoundTrigger account is reported, not re-sent."""
    from services.solana_service import ChainNotConfigured

    trigger = get_trigger(engine, round_id, trigger_index)
    if trigger is None:
        raise LookupError("trigger not found")
    svc = sol.solana_service
    if not svc.program_enabled or not rpc_is_devnet(settings.solana_rpc_url) or svc.signer_source != "env":
        raise ChainNotConfigured(
            "Setting a trigger on chain needs SOLANA_PROGRAM_ID, a devnet SOLANA_RPC_URL and SOLANA_KEYPAIR "
            "(the round authority)."
        )
    oracle = trigger["oracle_authority"]
    if not oracle:
        raise ValueError("the trigger has no oracle authority; set one or set ORACLE_KEYPAIR")
    tp = _tp()
    program_id = svc.program_id
    authority = svc.keypair.pubkey()
    round_address = tp.round_pda(program_id, authority, tp.to_u64_id(round_id))
    if svc.fetch_round_state(round_id) is None:
        raise ValueError("the round is not open on chain yet (POST /api/v1/admin/chain/init-round/{round_id})")
    pda = tp.trigger_pda(program_id, round_address, trigger_index)
    existing = svc._fetch_account_data(pda)
    tx = None
    if existing:
        state = tp.decode_round_trigger(existing)
        set_at = datetime.fromtimestamp(state.set_at, timezone.utc).isoformat()
    else:
        ix, _ = tp.set_trigger_ix(
            program_id,
            authority,
            round_address,
            trigger_index=trigger_index,
            metric_id=int(trigger["metric_id"]),
            threshold=int(trigger["threshold_fixed"]),
            tranche_amount=int(trigger["tranche_base_units"]),
            mint=tp.parse_pubkey(trigger["mint"]),
            ngo_wallet=tp.parse_pubkey(trigger["ngo_wallet"]),
            oracle_authority=tp.parse_pubkey(oracle),
        )
        tx = svc._send_instructions([ix])
        set_at = _now().isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE round_triggers SET trigger_pda = :pda, set_tx = COALESCE(:tx, set_tx, 'existing'), set_at = :set_at, "
                "updated_at = :now WHERE round_id = :r AND trigger_index = :i"
            ),
            {"pda": str(pda), "tx": tx, "set_at": set_at, "now": _now().isoformat(), "r": round_id, "i": trigger_index},
        )
    return {
        "status": "already_on_chain" if existing else "set",
        "trigger_pda": str(pda),
        "escrow": str(tp.associated_token_address(pda, tp.parse_pubkey(trigger["mint"]))),
        "tx_signature": tx,
        "explorer_url": explorer_tx_url(tx),
    }


# ---------------------------------------------------------------------------
# The oracle run
# ---------------------------------------------------------------------------
def _release_blockers(trigger: dict) -> list[str]:
    """Reasons a crossing cannot be sent, judged without any RPC."""
    reasons: list[str] = []
    if not sol.SOLANA_SDK_AVAILABLE:
        return ["solana_sdk_missing"]
    if sol.solana_service.program_id is None:
        reasons.append("program_not_configured")
    if not rpc_is_devnet(settings.solana_rpc_url):
        reasons.append("cluster_not_devnet")
    kp = oracle_keypair()
    if kp is None:
        reasons.append("oracle_keypair_not_set")
    elif trigger.get("oracle_authority") and str(kp.pubkey()) != trigger["oracle_authority"]:
        reasons.append("oracle_keypair_does_not_match_trigger")
    if not trigger.get("oracle_authority"):
        reasons.append("trigger_has_no_oracle_authority")
    if not trigger.get("set_tx"):
        reasons.append("trigger_not_on_chain")
    return reasons


def check_trigger(engine: Engine, trigger: dict) -> dict:
    """Run one trigger check and store it. Never raises."""
    tp = _tp()
    with engine.connect() as conn:
        region = conn.execute(
            text("SELECT region_id FROM funding_rounds WHERE id = :id"), {"id": trigger["round_id"]}
        ).scalar()
        reading = latest_reading(conn, region, trigger["metric"]) if region else None
    if region is None:
        return _record_check(engine, trigger, None, None, DECISION_NO_DATA, "funding_round_not_found")
    if reading is None:
        return _record_check(engine, trigger, region, None, DECISION_NO_DATA,
                             f"no stored {trigger['metric']} reading for {region}")

    set_from = _iso_unix(trigger.get("set_at")) or _iso_unix(trigger["created_at"]) or 0
    if observation_unix(reading["date"]) < tp.day_start(set_from):
        return _record_check(engine, trigger, region, reading, DECISION_BEFORE_TRIGGER,
                             "the latest reading is older than the trigger")
    if tp.to_fixed_point(reading["value"]) < int(trigger["threshold_fixed"]):
        return _record_check(engine, trigger, region, reading, DECISION_BELOW)

    blockers = _release_blockers(trigger)
    if blockers:
        logger.info("Trigger %s/%s crossed but would not send: %s", trigger["round_id"], trigger["trigger_index"], blockers)
        return _record_check(engine, trigger, region, reading, DECISION_WOULD_RELEASE, ", ".join(blockers))

    addresses = chain_addresses(trigger["round_id"], int(trigger["trigger_index"]), trigger["mint"], trigger["ngo_wallet"])
    if addresses is None:
        return _record_check(engine, trigger, region, reading, DECISION_WOULD_RELEASE, "round_authority_unknown")
    svc = sol.solana_service
    try:
        data = svc._fetch_account_data(addresses["trigger_pda"])
        if not data:
            return _record_check(engine, trigger, region, reading, DECISION_WOULD_RELEASE, "trigger_account_missing_on_chain")
        state = tp.decode_round_trigger(data)
        if state.released:
            _mark_released(engine, trigger, trigger.get("release_tx"))
            return _record_check(engine, trigger, region, reading, DECISION_ALREADY_RELEASED,
                                 "the trigger account is already released")
        balance = tp.token_account_amount(
            svc._fetch_account_data(addresses["escrow"]), addresses["mint"], addresses["trigger_pda"]
        )
        if balance is None or balance < state.tranche_amount:
            return _record_check(engine, trigger, region, reading, DECISION_WOULD_RELEASE,
                                 f"escrow_underfunded (holds {balance or 0} of {state.tranche_amount} base units)")
        kp = oracle_keypair()
        signature = _send_signed(kp, build_release_instructions(trigger, addresses, reading, kp.pubkey()))
    except Exception as exc:
        logger.warning("Trigger release failed for %s/%s: %s", trigger["round_id"], trigger["trigger_index"], exc)
        return _record_check(engine, trigger, region, reading, DECISION_FAILED, f"rpc_error: {type(exc).__name__}")
    _mark_sent(engine, trigger, signature)
    logger.info("Trigger %s/%s release sent: %s", trigger["round_id"], trigger["trigger_index"], signature)
    return _record_check(engine, trigger, region, reading, DECISION_SENT,
                         "sent; marked released once the trigger account shows it", signature)


def run_oracle(engine: Engine) -> dict:
    """Check every trigger that has not paid out. One run at a time."""
    ensure_tables(engine)
    with _run_lock:
        triggers = [t for t in get_triggers(engine) if not t["released"]]
        counts: dict[str, int] = {}
        checks = []
        for trigger in triggers:
            try:
                check = check_trigger(engine, trigger)
            except Exception as exc:  # a broken row must not stop the others
                logger.error("Trigger check crashed for %s: %s", trigger.get("round_id"), exc)
                continue
            counts[check["decision"]] = counts.get(check["decision"], 0) + 1
            checks.append({k: check[k] for k in ("round_id", "trigger_index", "decision", "reason", "tx_signature")})
        return {"checked": len(checks), "decisions": counts, "checks": checks}


def run_oracle_safely(engine: Engine) -> dict:
    """run_oracle for the ingestion runner: never raises."""
    try:
        return run_oracle(engine)
    except Exception as exc:
        logger.error("Trigger oracle failed: %s", exc)
        return {"error": type(exc).__name__}


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------
def trigger_view(engine: Engine, trigger: dict) -> dict:
    """A trigger with its latest reading, chain addresses and plain-language summary."""
    tp = _tp()
    unit = tp.METRICS[trigger["metric"]][2]
    with engine.connect() as conn:
        round_row = conn.execute(
            text("SELECT region_id, title FROM funding_rounds WHERE id = :id"), {"id": trigger["round_id"]}
        ).fetchone()
        region = round_row.region_id if round_row else None
        reading = latest_reading(conn, region, trigger["metric"]) if region else None
    addresses = None
    try:
        addresses = chain_addresses(trigger["round_id"], int(trigger["trigger_index"]), trigger["mint"], trigger["ngo_wallet"])
    except Exception:  # pragma: no cover - only with a broken SDK install
        addresses = None
    escrow = str(addresses["escrow"]) if addresses else None
    trigger_pda = trigger.get("trigger_pda") or (str(addresses["trigger_pda"]) if addresses else None)
    crossed = None
    if reading is not None:
        crossed = tp.to_fixed_point(reading["value"]) >= int(trigger["threshold_fixed"])
    return {
        "round_id": trigger["round_id"],
        "trigger_index": trigger["trigger_index"],
        "region_id": region,
        "metric": trigger["metric"],
        "metric_id": trigger["metric_id"],
        "metric_unit": unit,
        "threshold": trigger["threshold"],
        "tranche_usdc": trigger["tranche_usdc"],
        "tranche_base_units": trigger["tranche_base_units"],
        "mint": trigger["mint"],
        "ngo_wallet": trigger["ngo_wallet"],
        "ngo_name": trigger["ngo_name"],
        "oracle_authority": trigger["oracle_authority"],
        "created_at": trigger["created_at"],
        "on_chain": bool(trigger["set_tx"]),
        "set_tx": trigger["set_tx"] if trigger["set_tx"] != "existing" else None,
        "set_explorer_url": explorer_tx_url(trigger["set_tx"]) if trigger["set_tx"] != "existing" else None,
        "trigger_pda": trigger_pda,
        "trigger_explorer_url": explorer_address_url(trigger_pda) if trigger["set_tx"] else None,
        "escrow": escrow,
        "escrow_explorer_url": explorer_address_url(escrow) if trigger["set_tx"] else None,
        "released": trigger["released"],
        "release_tx": trigger["release_tx"],
        "release_explorer_url": explorer_tx_url(trigger["release_tx"]),
        "released_at": trigger["released_at"],
        "latest_reading": reading,
        "crossed": crossed,
    }


def round_triggers_view(engine: Engine, round_id: str, limit: int = 50) -> dict:
    triggers = [trigger_view(engine, t) for t in get_triggers(engine, round_id)]
    return {
        "round_id": round_id,
        "triggers": triggers,
        "checks": list_checks(engine, round_id, limit),
        "sending_enabled": rpc_is_devnet(settings.solana_rpc_url) and oracle_keypair() is not None,
        "cluster": "devnet",
    }
