"""Public impact view of funding rounds, read from the THRESHOLD program.

Reads
-----
For each DB funding round, the FundingRound account is fetched with
getAccountInfo (through solana_service._fetch_account_data) and decoded with
threshold_program.decode_funding_round when:

- SOLANA_PROGRAM_ID is a valid pubkey, and
- an authority is known: SOLANA_AUTHORITY_PUBKEY, else the signer's pubkey when
  a signer is set up (SOLANA_KEYPAIR, or SOLANA_AUTO_AIRDROP's in-memory key).

Each read is cached in memory for CHAIN_CACHE_SECONDS (hits, misses and RPC
errors alike), and dropped after an admin write to that round.

A round's ``source`` is "chain" when the account was read, "database" when no
chain is configured or the round was never opened on chain, and "unavailable"
when the RPC failed or the account could not be decoded (database values are
shown then, with a note). Impact scores are never filled in: they stay null
until record_impact (or its memo fallback) has been called for the round.

Writes (admin, devnet only)
---------------------------
submit_progress_report / record_impact go through the program when the signer
and program are ready and the on-chain state allows the step; otherwise an SPL
Memo is written (signer ready), otherwise a local "mock" row. Every write is
mirrored in impact_progress_reports / impact_scores.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings
from services import solana_service as sol

logger = logging.getLogger(__name__)

CHAIN_CACHE_SECONDS = 60.0
DEFAULT_TRANCHES = (40, 30, 30)
MAX_REPORT_HASH_LEN = 64  # programs/threshold_fund/src/logic.rs

IMPACT_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS impact_progress_reports (
        id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        report_number INTEGER,
        report_hash TEXT NOT NULL,
        report_url TEXT,
        tx_hash TEXT NOT NULL,
        record_type TEXT NOT NULL,
        status TEXT NOT NULL,
        fallback_reason TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS impact_scores (
        id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        pre_score INTEGER NOT NULL,
        post_score INTEGER NOT NULL,
        tx_hash TEXT NOT NULL,
        record_type TEXT NOT NULL,
        status TEXT NOT NULL,
        fallback_reason TEXT,
        created_at TEXT NOT NULL
    )
    """,
)

_tables_lock = threading.Lock()
_tables_ready: set[int] = set()


def ensure_tables(db: Session) -> None:
    """Create the mirror tables once per engine (CREATE TABLE IF NOT EXISTS)."""
    bind = db.get_bind()
    key = id(bind)
    if key in _tables_ready:
        return
    with _tables_lock:
        if key in _tables_ready:
            return
        with bind.begin() as conn:
            for ddl in IMPACT_TABLES:
                conn.execute(text(ddl))
        _tables_ready.add(key)


# ───────────────────────────────────────────────────────────── chain reads
@dataclass
class ChainRead:
    outcome: str  # "found" | "missing" | "error" | "not_configured"
    state: Any = None
    address: Optional[str] = None
    program_id: Optional[str] = None
    authority: Optional[str] = None
    fetched_at: Optional[str] = None
    cached: bool = False
    error: Optional[str] = None


class _ChainCache:
    def __init__(self, ttl: float = CHAIN_CACHE_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self.clock = clock
        self._items: dict[tuple, tuple[float, ChainRead]] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple) -> Optional[ChainRead]:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            expires, value = item
            if self.clock() >= expires:
                del self._items[key]
                return None
            return value

    def put(self, key: tuple, value: ChainRead) -> None:
        with self._lock:
            self._items[key] = (self.clock() + self.ttl, value)

    def invalidate_round(self, round_id: str) -> None:
        with self._lock:
            for key in [k for k in self._items if k[-1] == round_id]:
                del self._items[key]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


chain_cache = _ChainCache()


def chain_config() -> tuple[Optional[Any], Optional[Any]]:
    """(program_id, authority) as Pubkeys, or (None, None) when reads are not configured."""
    if not sol.SOLANA_SDK_AVAILABLE:
        return None, None
    program_id = sol.solana_service.program_id
    if program_id is None:
        return None, None
    authority = sol.tp.parse_pubkey(settings.solana_authority_pubkey)
    if authority is None and sol.solana_service.keypair is not None and sol.solana_service.is_ready:
        authority = sol.solana_service.keypair.pubkey()
    if authority is None:
        return program_id, None
    return program_id, authority


def read_round(round_id: str, *, allow_fetch: bool = True) -> ChainRead:
    """On-chain FundingRound for a DB round id (cached for CHAIN_CACHE_SECONDS).

    allow_fetch=False answers from the cache only (an uncached round reads as an
    RPC error); the list view uses it after one RPC failure so a dead endpoint
    costs one timeout, not one per round."""
    program_id, authority = chain_config()
    if program_id is None or authority is None:
        return ChainRead(outcome="not_configured", program_id=str(program_id) if program_id else None)
    tp = sol.tp
    key = (str(program_id), str(authority), round_id)
    hit = chain_cache.get(key)
    if hit is not None:
        return ChainRead(**{**hit.__dict__, "cached": True})

    address = tp.round_pda(program_id, authority, tp.to_u64_id(round_id))
    if not allow_fetch:
        return ChainRead(
            outcome="error", error="rpc_failed", address=str(address),
            program_id=str(program_id), authority=str(authority),
        )
    base = {
        "address": str(address),
        "program_id": str(program_id),
        "authority": str(authority),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        data = sol.solana_service._fetch_account_data(address)
    except Exception as exc:
        logger.warning("Impact read: getAccountInfo failed for %s: %s", round_id, exc)
        result = ChainRead(outcome="error", error="rpc_failed", **base)
    else:
        if not data:
            result = ChainRead(outcome="missing", **base)
        else:
            try:
                state = tp.decode_funding_round(data)
                if state.round_id != tp.to_u64_id(round_id):
                    raise ValueError("round id mismatch")
                result = ChainRead(outcome="found", state=state, **base)
            except Exception as exc:
                logger.warning("Impact read: could not decode round %s: %s", round_id, exc)
                result = ChainRead(outcome="error", error="decode_failed", **base)
    chain_cache.put(key, result)
    return result


def explorer_address_url(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    return f"https://explorer.solana.com/address/{address}?cluster={sol._explorer_cluster()}"


def network_label() -> str:
    """A display label for the configured RPC (never the URL, which can carry an API key)."""
    url = settings.solana_rpc_url or ""
    if not url:
        return "solana-devnet"
    if not sol.rpc_is_devnet_or_local(url):
        return "solana-custom-rpc"
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        host = ""
    return "solana-devnet" if "devnet" in host else "solana-localnet"


# ───────────────────────────────────────────────────────────── DB helpers
ROUND_SQL = """
    SELECT fr.id, fr.region_id, r.name AS region_name, fr.title, fr.target_amount,
           fr.raised_amount, fr.status, fr.deadline
    FROM funding_rounds fr
    LEFT JOIN regions r ON r.id = fr.region_id
"""


def db_rounds(db: Session, round_id: Optional[str] = None) -> list:
    if round_id is not None:
        return db.execute(text(ROUND_SQL + " WHERE fr.id = :round_id"), {"round_id": round_id}).fetchall()
    return db.execute(text(ROUND_SQL + " ORDER BY fr.status ASC, fr.deadline ASC")).fetchall()


def _group(rows) -> dict[str, list]:
    out: dict[str, list] = {}
    for row in rows:
        out.setdefault(row.round_id, []).append(row)
    return out


def _round_filter(round_ids: Optional[list[str]]) -> tuple[str, dict]:
    if round_ids is None:
        return "", {}
    if not round_ids:
        return " AND 1 = 0", {}
    names = {f"r{i}": rid for i, rid in enumerate(round_ids)}
    return " AND round_id IN (" + ", ".join(f":{n}" for n in names) + ")", names


def ledger_rows(db: Session, round_ids: Optional[list[str]] = None) -> dict[str, list]:
    where, params = _round_filter(round_ids)
    rows = db.execute(
        text(
            "SELECT tx_hash, round_id, tranche, amount_usdc, timestamp, status, record_type "
            f"FROM solana_transactions WHERE tranche >= 0{where} ORDER BY timestamp DESC"
        ),
        params,
    ).fetchall()
    return _group(rows)


def report_rows(db: Session, round_ids: Optional[list[str]] = None) -> dict[str, list]:
    where, params = _round_filter(round_ids)
    rows = db.execute(
        text(f"SELECT * FROM impact_progress_reports WHERE 1 = 1{where} ORDER BY created_at ASC"), params
    ).fetchall()
    return _group(rows)


def score_rows(db: Session, round_ids: Optional[list[str]] = None) -> dict[str, list]:
    where, params = _round_filter(round_ids)
    rows = db.execute(
        text(f"SELECT * FROM impact_scores WHERE 1 = 1{where} ORDER BY created_at ASC"), params
    ).fetchall()
    return _group(rows)


def _ledger_record(row) -> dict:
    on_chain = row.status == sol.STATUS_ON_CHAIN
    return {
        "tx_hash": row.tx_hash,
        "kind": "contribution" if int(row.tranche) == 0 else "disbursement",
        "record_type": sol.record_type_for(row.status, row.record_type),
        "on_chain": on_chain,
        "explorer_url": sol.explorer_url(row.tx_hash, on_chain),
        "amount_usd": float(row.amount_usdc),
        "round_id": row.round_id,
        "tranche": int(row.tranche),
        "status": row.status,
        "timestamp": row.timestamp,
    }


def _mirror_proof(row) -> dict:
    on_chain = row.status == sol.STATUS_ON_CHAIN
    return {
        "tx_hash": row.tx_hash,
        "explorer_url": sol.explorer_url(row.tx_hash, on_chain),
        "record_type": row.record_type,
        "on_chain": on_chain,
    }


# ───────────────────────────────────────────────────────────── view builder
def _iso_from_unix(value: Optional[int]) -> Optional[str]:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _notes(read: ChainRead) -> tuple[str, Optional[str]]:
    if read.outcome == "found":
        return "chain", None
    if read.outcome == "not_configured":
        if read.program_id:
            return "database", (
                "No authority pubkey to read rounds with: set SOLANA_AUTHORITY_PUBKEY or SOLANA_KEYPAIR. "
                "Showing the app's database records."
            )
        return "database", (
            "No Solana program is configured (SOLANA_PROGRAM_ID), so this view shows the app's database records."
        )
    if read.outcome == "missing":
        return "database", "This round has not been opened on the Solana program yet; showing the app's database records."
    if read.error == "decode_failed":
        return "unavailable", "The on-chain account could not be decoded as a THRESHOLD round; showing database records."
    return "unavailable", "Couldn't reach the Solana RPC just now; showing the app's database records."


def build_round(row, read: ChainRead, ledger: list, reports: list, scores: list, *, include_ledger: bool) -> dict:
    tp = sol.tp
    source, note = _notes(read)
    state = read.state if source == "chain" else None

    disbursements: dict[int, Any] = {}
    for rec in ledger:  # newest first: keep the latest record per tranche
        t = int(rec.tranche)
        if t > 0 and t not in disbursements:
            disbursements[t] = rec

    if state is not None:
        raised_usd = state.raised_amount / 100.0
        target_usd = state.target_amount / 100.0
        percentages = list(state.tranche_percentages)
        released = list(state.tranche_released)
        amounts = [a / 100.0 for a in tp.tranche_amounts(state.raised_amount, percentages)]
        status = state.status
        deadline = _iso_from_unix(state.deadline)
        wallets = list(state.charity_wallets)
    else:
        raised_usd = float(row.raised_amount or 0)
        target_usd = float(row.target_amount or 0)
        percentages = list(DEFAULT_TRANCHES)
        released = [i + 1 in disbursements for i in range(3)]
        amounts = [float(disbursements[i + 1].amount_usdc) if i + 1 in disbursements else None for i in range(3)]
        status = row.status
        deadline = row.deadline
        wallets = []

    tranches = []
    for i in range(3):
        rec = disbursements.get(i + 1)
        step = {
            "index": i + 1,
            "percentage": int(percentages[i]),
            "released": bool(released[i]),
            "amount_usd": amounts[i],
        }
        if rec is not None:
            proof = _ledger_record(rec)
            step.update(
                tx_hash=rec.tx_hash,
                explorer_url=proof["explorer_url"],
                record_type=proof["record_type"],
                timestamp=rec.timestamp,
            )
        tranches.append(step)

    entries = []
    for rep in reports:
        entries.append({
            "report_number": rep.report_number,
            "report_hash": rep.report_hash,
            "report_url": rep.report_url,
            "origin": "app",
            "created_at": rep.created_at,
            **_mirror_proof(rep),
        })
    if state is not None:
        count = int(state.progress_reports)
        latest = state.progress_report_hash
        mirrored = {
            e["report_number"] for e in entries if e["record_type"] == sol.RECORD_PROGRAM and e["report_number"]
        }
        for k in range(1, count + 1):
            if k not in mirrored:
                entries.append({
                    "report_number": k,
                    "report_hash": latest if k == count else None,
                    "origin": "chain",
                    "on_chain": True,
                    "record_type": sol.RECORD_PROGRAM,
                })
        entries.sort(key=lambda e: (e["report_number"] is None, e["report_number"] or 0, str(e.get("created_at") or "")))
    else:
        count = len(entries)
        latest = entries[-1]["report_hash"] if entries else None

    impact: dict[str, Any] = {"recorded": False}
    if state is not None:
        pre, post = state.pre_score, state.post_score
        if pre is not None and post is not None:
            impact = {"recorded": True, "pre_score": pre, "post_score": post, "verified_on_chain": True}
            program_rows = [s for s in scores if s.record_type == sol.RECORD_PROGRAM]
            if program_rows:
                last = program_rows[-1]
                impact.update(recorded_at=last.created_at, **{k: v for k, v in _mirror_proof(last).items() if k != "on_chain"})
            else:
                impact["record_type"] = sol.RECORD_PROGRAM
    elif scores:
        last = scores[-1]
        proof = _mirror_proof(last)
        impact = {
            "recorded": True,
            "pre_score": int(last.pre_score),
            "post_score": int(last.post_score),
            "verified_on_chain": False,
            "recorded_at": last.created_at,
            "tx_hash": proof["tx_hash"],
            "explorer_url": proof["explorer_url"],
            "record_type": proof["record_type"],
        }
    if impact.get("recorded"):
        impact["change"] = int(impact["post_score"]) - int(impact["pre_score"])

    chain_info = None
    if read.address:
        chain_info = {
            "program_id": read.program_id,
            "authority": read.authority,
            "round_pda": read.address,
            "explorer_url": explorer_address_url(read.address) if source == "chain" else None,
            "fetched_at": read.fetched_at,
            "cached": read.cached,
        }
        if state is not None:
            chain_info.update(
                status=state.status,
                region_id=state.region_id,
                raised_amount_cents=state.raised_amount,
                target_amount_cents=state.target_amount,
                deadline_unix=state.deadline,
            )

    out = {
        "round_id": row.id,
        "title": row.title,
        "region_id": row.region_id,
        "region_name": row.region_name,
        "db_status": row.status,
        "status": status,
        "source": source,
        "note": note,
        "raised_usd": round(raised_usd, 2),
        "target_usd": round(target_usd, 2),
        "progress_pct": round(raised_usd / target_usd * 100, 1) if target_usd > 0 else None,
        "deadline": deadline,
        "charity_wallets": wallets,
        "tranches": tranches,
        "progress_reports": {"count": count, "latest_hash": latest, "reports": entries},
        "impact": impact,
        "chain": chain_info,
        "ledger_count": len(ledger),
    }
    if include_ledger:
        out["ledger"] = [_ledger_record(rec) for rec in ledger]
    return out


def list_rounds(db: Session) -> dict:
    ensure_tables(db)
    rows = db_rounds(db)
    ledgers, reports, scores = ledger_rows(db), report_rows(db), score_rows(db)
    rounds = []
    rpc_ok = True
    for row in rows:
        read = read_round(row.id, allow_fetch=rpc_ok)
        if read.outcome == "error" and read.error == "rpc_failed":
            rpc_ok = False
        rounds.append(
            build_round(
                row, read, ledgers.get(row.id, []), reports.get(row.id, []), scores.get(row.id, []),
                include_ledger=False,
            )
        )
    program_id, authority = chain_config()
    note = None
    if program_id is None:
        note = "No Solana program is configured, so rounds are shown from the app's database."
    elif authority is None:
        note = "SOLANA_PROGRAM_ID is set but no authority pubkey is known (SOLANA_AUTHORITY_PUBKEY or SOLANA_KEYPAIR)."
    return {
        "network": network_label(),
        "chain_configured": program_id is not None and authority is not None,
        "program_id": str(program_id) if program_id else None,
        "authority": str(authority) if authority else None,
        "note": note,
        "rounds": rounds,
    }


def get_round(db: Session, round_id: str) -> Optional[dict]:
    ensure_tables(db)
    rows = db_rounds(db, round_id)
    if not rows:
        return None
    row = rows[0]
    ids = [row.id]
    return build_round(
        row,
        read_round(row.id),
        ledger_rows(db, ids).get(row.id, []),
        report_rows(db, ids).get(row.id, []),
        score_rows(db, ids).get(row.id, []),
        include_ledger=True,
    )


# ───────────────────────────────────────────────────────────── admin writes
class ImpactConflict(Exception):
    """The step is not allowed for this round in the app's own records."""


def _memo(kind: str, round_id: str, **fields) -> str:
    body = {"app": sol.APP_TAG, "v": 1, "kind": kind, "round_id": round_id, **fields}
    return json.dumps(body, separators=(",", ":"), sort_keys=True)


def _released_tranches_db(db: Session, round_id: str) -> int:
    return len({
        int(r[0])
        for r in db.execute(
            text("SELECT DISTINCT tranche FROM solana_transactions WHERE round_id = :r AND tranche > 0"),
            {"r": round_id},
        ).fetchall()
    })


def _send(kind: str, round_id: str, program_step: Callable[[], tuple[str, Optional[int]]], memo: str) -> dict:
    """Program path, then memo, then mock; the same order as solana_service.record."""
    svc = sol.solana_service
    tx_hash = f"mock_{uuid.uuid4().hex}"
    status, on_chain, record_type = sol.STATUS_MOCK, False, sol.RECORD_MOCK
    fallback_reason: Optional[str] = None
    report_number: Optional[int] = None

    if svc.program_enabled:
        try:
            tx_hash, report_number = program_step()
            status, on_chain, record_type = sol.STATUS_ON_CHAIN, True, sol.RECORD_PROGRAM
            logger.info("THRESHOLD program %s submitted: %s", kind, tx_hash)
        except sol.ProgramPathSkipped as exc:
            fallback_reason = exc.reason
            logger.info("Program path skipped for %s %s (%s); using a memo", kind, round_id, exc.reason)
        except Exception as exc:
            fallback_reason = "program_tx_failed"
            logger.warning("THRESHOLD program %s failed, falling back to a memo: %s", kind, exc)
    elif settings.solana_program_id and svc.program_id is None:
        fallback_reason = "invalid_program_id"

    if record_type != sol.RECORD_PROGRAM and svc.is_ready:
        try:
            tx_hash = svc._send_memo(memo)
            status, on_chain, record_type = sol.STATUS_ON_CHAIN, True, sol.RECORD_MEMO
        except Exception as exc:
            logger.warning("Solana memo for %s failed, storing a mock record: %s", kind, exc)
            status = sol.STATUS_FAILED

    chain_cache.invalidate_round(round_id)
    return {
        "tx_hash": tx_hash,
        "status": status,
        "on_chain": on_chain,
        "record_type": record_type,
        "fallback_reason": fallback_reason,
        "report_number": report_number,
        "explorer_url": sol.explorer_url(tx_hash, on_chain),
    }


def resolve_report_hash(report_hash: Optional[str], report_url: Optional[str]) -> tuple[str, Optional[str]]:
    """(hash, url). A given hash must follow the program's rule; a URL alone is hashed (sha256 hex)."""
    url = report_url.strip() if report_url else None
    if url and not (url.startswith("https://") or url.startswith("http://")):
        raise ValueError("report_url must start with http:// or https://")
    if report_hash:
        value = report_hash.strip()
        if not (value and len(value) <= MAX_REPORT_HASH_LEN and value.isascii() and value.isalnum()):
            raise ValueError("report_hash must be 1-64 ASCII letters or digits (e.g. a sha256 hex digest or an IPFS CID)")
        return value, url
    if url:
        return hashlib.sha256(url.encode("utf-8")).hexdigest(), url
    raise ValueError("Give report_hash or report_url")


def submit_progress_report(db: Session, round_id: str, report_hash: str, report_url: Optional[str]) -> dict:
    ensure_tables(db)
    released = _released_tranches_db(db, round_id)
    if released == 0:
        raise ImpactConflict("Release the first tranche before filing a progress report")
    filed = db.execute(
        text("SELECT COUNT(*) FROM impact_progress_reports WHERE round_id = :r"), {"r": round_id}
    ).scalar() or 0
    if filed >= released:
        raise ImpactConflict(f"{filed} progress report(s) already filed for {released} released tranche(s)")

    svc = sol.solana_service
    tp = sol.tp

    def program_step() -> tuple[str, Optional[int]]:
        state = svc.fetch_round_state(round_id)
        if state is None:
            raise sol.ProgramPathSkipped("round_not_initialized_on_chain")
        if state.status != "deploying":
            raise sol.ProgramPathSkipped(f"round_{state.status}_on_chain_needs_deploying")
        if state.progress_reports >= state.released_count:
            raise sol.ProgramPathSkipped("progress_report_already_filed_on_chain")
        ix = tp.submit_progress_report_ix(svc.program_id, svc.keypair.pubkey(), svc.round_address(round_id), report_hash)
        return svc._send_instructions([ix]), state.progress_reports + 1

    result = _send("progress_report", round_id, program_step, _memo("progress_report", round_id, report_hash=report_hash))
    db.execute(
        text(
            """
            INSERT INTO impact_progress_reports (
                id, round_id, report_number, report_hash, report_url, tx_hash, record_type, status,
                fallback_reason, created_at
            ) VALUES (
                :id, :round_id, :report_number, :report_hash, :report_url, :tx_hash, :record_type, :status,
                :fallback_reason, :created_at
            )
            """
        ),
        {
            "id": f"rpt_{uuid.uuid4().hex[:16]}",
            "round_id": round_id,
            "report_number": result["report_number"],
            "report_hash": report_hash,
            "report_url": report_url,
            "tx_hash": result["tx_hash"],
            "record_type": result["record_type"],
            "status": result["status"],
            "fallback_reason": result["fallback_reason"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {**result, "report_hash": report_hash, "report_url": report_url}


def record_impact(db: Session, round_id: str, pre_score: int, post_score: int) -> dict:
    ensure_tables(db)
    if not (0 <= pre_score <= 100 and 0 <= post_score <= 100):
        raise ValueError("Impact scores must be between 0 and 100")
    if _released_tranches_db(db, round_id) == 0:
        raise ImpactConflict("Impact can only be recorded after a tranche has been released")

    svc = sol.solana_service
    tp = sol.tp

    def program_step() -> tuple[str, Optional[int]]:
        state = svc.fetch_round_state(round_id)
        if state is None:
            raise sol.ProgramPathSkipped("round_not_initialized_on_chain")
        if state.released_count == 0:
            raise sol.ProgramPathSkipped("no_tranche_released_on_chain")
        ix = tp.record_impact_ix(svc.program_id, svc.keypair.pubkey(), svc.round_address(round_id), pre_score, post_score)
        return svc._send_instructions([ix]), None

    result = _send(
        "impact", round_id, program_step, _memo("impact", round_id, pre_score=pre_score, post_score=post_score)
    )
    db.execute(
        text(
            """
            INSERT INTO impact_scores (
                id, round_id, pre_score, post_score, tx_hash, record_type, status, fallback_reason, created_at
            ) VALUES (
                :id, :round_id, :pre_score, :post_score, :tx_hash, :record_type, :status, :fallback_reason, :created_at
            )
            """
        ),
        {
            "id": f"imp_{uuid.uuid4().hex[:16]}",
            "round_id": round_id,
            "pre_score": pre_score,
            "post_score": post_score,
            "tx_hash": result["tx_hash"],
            "record_type": result["record_type"],
            "status": result["status"],
            "fallback_reason": result["fallback_reason"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {**result, "pre_score": pre_score, "post_score": post_score}
