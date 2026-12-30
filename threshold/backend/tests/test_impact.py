"""Public impact page (/api/v1/impact): IDL-exact decoding, chain/database/
unavailable sources, the 60 s read cache, and the admin progress-report and
impact writes (program -> memo -> mock). No RPC is reached: account reads and
sends go through the FakeChain from test_chain_and_limits.
"""
from __future__ import annotations

import hashlib
import json
import struct
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from solders.keypair import Keypair
from sqlalchemy import text

from services import impact_service
from services import threshold_program as tp
from services.solana_service import solana_service
from tests.test_chain_and_limits import SIGNER, chain, memo_only  # noqa: F401  (fixtures)
from tests.test_threshold_program import PROGRAM_ID

IDL = json.loads(
    (Path(__file__).resolve().parents[2] / "blockchain" / "idl" / "threshold_fund.json").read_text()
)
TYPES = {t["name"]: t["type"] for t in IDL["types"]}


# ── IDL-driven Borsh encoder (independent of the decoder under test) ─────────
def borsh(type_ref, value) -> bytes:
    if type_ref == "u8":
        return struct.pack("<B", value)
    if type_ref == "bool":
        return b"\x01" if value else b"\x00"
    if type_ref == "u32":
        return struct.pack("<I", value)
    if type_ref == "u64":
        return struct.pack("<Q", value)
    if type_ref == "i64":
        return struct.pack("<q", value)
    if type_ref == "string":
        raw = value.encode()
        return struct.pack("<I", len(raw)) + raw
    if type_ref == "pubkey":
        return bytes(value)
    if "vec" in type_ref:
        return struct.pack("<I", len(value)) + b"".join(borsh(type_ref["vec"], v) for v in value)
    if "array" in type_ref:
        inner, n = type_ref["array"]
        assert len(value) == n
        return b"".join(borsh(inner, v) for v in value)
    if "option" in type_ref:
        return b"\x00" if value is None else b"\x01" + borsh(type_ref["option"], value)
    if "defined" in type_ref:
        definition = TYPES[type_ref["defined"]["name"]]
        if definition["kind"] == "enum":
            names = [v["name"] for v in definition["variants"]]
            return struct.pack("<B", names.index(value))
        return b"".join(borsh(f["type"], value[f["name"]]) for f in definition["fields"])
    raise AssertionError(f"unsupported IDL type {type_ref!r}")


def idl_account(name: str, value: dict) -> bytes:
    disc = next(a["discriminator"] for a in IDL["accounts"] if a["name"] == name)
    return bytes(disc) + borsh({"defined": {"name": name}}, value) + bytes(64)


WALLETS = [Keypair.from_seed(bytes([i] * 32)).pubkey() for i in (3, 4, 5)]


@pytest.mark.parametrize(
    "variant",
    [
        dict(status="Open", released=[False, False, False], report=None, pre=None, post=None, reports=0),
        dict(status="Deploying", released=[True, True, False], report="a1" * 32, pre=41, post=None, reports=2),
        dict(status="Closed", released=[True, True, True], report="Qm123abc", pre=0, post=100, reports=2),
    ],
)
def test_decoder_matches_idl_layout(variant) -> None:
    value = {
        "bump": 251,
        "round_id": 2**63 + 12345,
        "region_id": "coral_triangle",
        "authority": SIGNER.pubkey(),
        "target_amount": 123_456_789,
        "raised_amount": 98_765,
        "deadline": -5 if variant["status"] == "Closed" else 1_900_000_000,
        "status": variant["status"],
        "charity_wallets": WALLETS,
        "tranche_percentages": [50, 25, 25],
        "tranche_released": variant["released"],
        "progress_report_hash": variant["report"],
        "pre_score": variant["pre"],
        "post_score": variant["post"],
        "progress_reports": variant["reports"],
    }
    state = tp.decode_funding_round(idl_account("FundingRound", value))
    assert state.bump == 251
    assert state.round_id == value["round_id"]
    assert state.region_id == "coral_triangle"
    assert state.authority == str(SIGNER.pubkey())
    assert (state.target_amount, state.raised_amount, state.deadline) == (123_456_789, 98_765, value["deadline"])
    assert state.status == variant["status"].lower()
    assert state.charity_wallets == [str(w) for w in WALLETS]
    assert state.tranche_percentages == [50, 25, 25]
    assert state.tranche_released == variant["released"]
    assert state.progress_report_hash == variant["report"]
    assert (state.pre_score, state.post_score) == (variant["pre"], variant["post"])
    assert state.progress_reports == variant["reports"]


def test_decoder_covers_every_idl_field_and_status() -> None:
    idl_fields = [f["name"] for f in TYPES["FundingRound"]["fields"]]
    decoded = set(tp.FundingRoundState.__dataclass_fields__)
    assert set(idl_fields) <= decoded
    assert [v["name"].lower() for v in TYPES["RoundStatus"]["variants"]] == list(tp.ROUND_STATUSES)
    disc = next(a["discriminator"] for a in IDL["accounts"] if a["name"] == "FundingRound")
    assert bytes(disc) == tp.FUNDING_ROUND_ACCOUNT_DISCRIMINATOR


def test_tranche_amounts_match_program_rounding() -> None:
    # logic.rs: floor shares for the first two, remainder for the last.
    assert tp.tranche_amounts(1001, [40, 30, 30]) == [400, 300, 301]
    assert tp.tranche_amounts(0, [40, 30, 30]) == [0, 0, 0]
    assert sum(tp.tranche_amounts(999_999, [33, 33, 34])) == 999_999


def test_report_hash_rules() -> None:
    h, url = impact_service.resolve_report_hash(None, " https://example.org/report.pdf ")
    assert url == "https://example.org/report.pdf"
    assert h == hashlib.sha256(b"https://example.org/report.pdf").hexdigest() == tp.report_hash_for_url(url)
    assert impact_service.resolve_report_hash("abc123", None) == ("abc123", None)
    for bad in ("", "x" * 65, "abc-123", "héllo"):
        with pytest.raises(ValueError):
            impact_service.resolve_report_hash(bad or None, None)
    with pytest.raises(ValueError):
        impact_service.resolve_report_hash(None, "ftp://example.org/x")


# ── fixtures ─────────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def fresh_cache():
    impact_service.chain_cache.clear()
    yield
    impact_service.chain_cache.clear()


@pytest.fixture
def make_round(client):
    """A throwaway DB round (and its solana_transactions rows), removed afterwards."""
    from database import engine

    created: list[str] = []

    def _make(*, raised: float = 1000.0, target: float = 2000.0, released: tuple = (), status: str = "active") -> str:
        rid = f"round_imp_{uuid.uuid4().hex[:8]}"
        deadline = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline)"
                    " VALUES (:id, 'baltic_sea', 'Impact test round', :t, :r, :s, :d)"
                ),
                {"id": rid, "t": target, "r": raised, "s": status, "d": deadline},
            )
            for tranche in released:
                conn.execute(
                    text(
                        "INSERT INTO solana_transactions (tx_hash, from_wallet, to_wallet, amount_usdc, memo, round_id,"
                        " tranche, timestamp, status, record_type) VALUES (:h, 'w', 'c', :a, '{}', :rid, :t, :ts,"
                        " 'submitted_on_chain', 'program')"
                    ),
                    {
                        "h": f"Sig{tranche}{uuid.uuid4().hex}",
                        "a": raised * (0.4 if tranche == 1 else 0.3),
                        "rid": rid,
                        "t": tranche,
                        "ts": f"2026-12-0{tranche}T10:00:00+00:00",
                    },
                )
        created.append(rid)
        return rid

    yield _make
    with engine.begin() as conn:
        for rid in created:
            for table in ("funding_rounds",):
                conn.execute(text(f"DELETE FROM {table} WHERE id = :r"), {"r": rid})
            for table in ("solana_transactions", "impact_progress_reports", "impact_scores"):
                conn.execute(text(f"DELETE FROM {table} WHERE round_id = :r"), {"r": rid})


def _round(payload: dict, rid: str) -> dict:
    return next(r for r in payload["rounds"] if r["round_id"] == rid)


# ── reads ────────────────────────────────────────────────────────────────────
def test_list_without_chain_is_database_view(client, make_round) -> None:
    rid = make_round(raised=500, target=2000, released=(1,))
    res = client.get("/api/v1/impact/rounds")
    assert res.status_code == 200
    body = res.json()
    assert body["chain_configured"] is False and body["program_id"] is None
    assert "No Solana program" in body["note"]
    db_count = len(client.get("/api/v1/funding/rounds").json())
    assert len(body["rounds"]) == db_count
    item = _round(body, rid)
    assert item["source"] == "database" and "SOLANA_PROGRAM_ID" in item["note"]
    assert item["raised_usd"] == 500 and item["target_usd"] == 2000 and item["progress_pct"] == 25.0
    assert [t["released"] for t in item["tranches"]] == [True, False, False]
    assert item["tranches"][0]["explorer_url"].startswith("https://explorer.solana.com/tx/Sig1")
    assert item["tranches"][1]["amount_usd"] is None
    assert item["impact"] == {
        "recorded": False, "pre_score": None, "post_score": None, "change": None, "verified_on_chain": False,
        "tx_hash": None, "explorer_url": None, "record_type": None, "recorded_at": None,
    }
    assert item["progress_reports"] == {"count": 0, "latest_hash": None, "reports": []}
    assert item["chain"] is None and item["ledger"] is None and item["ledger_count"] == 1


def test_detail_404_and_ledger(client, make_round) -> None:
    assert client.get("/api/v1/impact/rounds/round_nope").status_code == 404
    rid = make_round(released=(1, 2))
    body = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert body["ledger_count"] == 2 and len(body["ledger"]) == 2
    assert {r["kind"] for r in body["ledger"]} == {"disbursement"}
    assert all(r["explorer_url"].startswith("https://explorer.solana.com/tx/") for r in body["ledger"])


def test_chain_source_reads_the_round_pda(client, chain, make_round) -> None:  # noqa: F811
    rid = make_round(raised=10, target=20, released=(1, 2))
    chain.set_round(
        rid, status=2, raised=1_500_000, target=2_000_000, wallets=tuple(WALLETS[:2]),
        released=(True, True, False), report="ff" * 32, reports=1,
    )
    item = _round(client.get("/api/v1/impact/rounds").json(), rid)
    assert item["source"] == "chain" and item["note"] is None
    assert item["status"] == "deploying" and item["db_status"] == "active"
    assert item["raised_usd"] == 15_000 and item["target_usd"] == 20_000 and item["progress_pct"] == 75.0
    assert item["charity_wallets"] == [str(w) for w in WALLETS[:2]]
    assert [t["released"] for t in item["tranches"]] == [True, True, False]
    assert [t["amount_usd"] for t in item["tranches"]] == [6000.0, 4500.0, 4500.0]
    assert item["tranches"][1]["tx_hash"].startswith("Sig2")
    pda = str(tp.round_pda(PROGRAM_ID, SIGNER.pubkey(), tp.to_u64_id(rid)))
    assert item["chain"]["round_pda"] == pda
    assert item["chain"]["explorer_url"] == f"https://explorer.solana.com/address/{pda}?cluster=devnet"
    assert item["chain"]["raised_amount_cents"] == 1_500_000
    # Report filed on chain with no app record: counted, latest hash shown.
    reports = item["progress_reports"]
    assert reports["count"] == 1 and reports["latest_hash"] == "ff" * 32
    assert reports["reports"] == [{
        "report_number": 1, "report_hash": "ff" * 32, "report_url": None, "tx_hash": None, "explorer_url": None,
        "record_type": "program", "on_chain": True, "origin": "chain", "created_at": None,
    }]
    # No record_impact yet: scores stay null.
    assert item["impact"]["recorded"] is False and item["impact"]["pre_score"] is None


def test_chain_impact_scores_only_from_chain(client, chain, make_round) -> None:  # noqa: F811
    rid = make_round(released=(1,))
    chain.set_round(rid, status=2, raised=100, released=(True, False, False), pre=30, post=55)
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["impact"]["recorded"] is True
    assert (item["impact"]["pre_score"], item["impact"]["post_score"], item["impact"]["change"]) == (30, 55, 25)
    assert item["impact"]["verified_on_chain"] is True and item["impact"]["record_type"] == "program"


def test_round_not_on_chain_is_database_with_note(client, chain, make_round) -> None:  # noqa: F811
    rid = make_round()
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["source"] == "database" and "not been opened" in item["note"]
    assert item["chain"]["round_pda"] and item["chain"]["explorer_url"] is None


def test_rpc_failure_is_unavailable(client, chain, make_round, monkeypatch) -> None:  # noqa: F811
    rid = make_round(raised=700)

    def boom(address):
        raise RuntimeError("rpc down")

    monkeypatch.setattr(solana_service, "_fetch_account_data", boom)
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["source"] == "unavailable" and "Solana RPC" in item["note"]
    assert item["raised_usd"] == 700  # database values, not invented ones


def test_list_stops_fetching_after_one_rpc_failure(client, chain, make_round, monkeypatch) -> None:  # noqa: F811
    make_round()
    make_round()
    calls = []

    def boom(address):
        calls.append(address)
        raise RuntimeError("rpc down")

    monkeypatch.setattr(solana_service, "_fetch_account_data", boom)
    body = client.get("/api/v1/impact/rounds").json()
    assert len(body["rounds"]) >= 2
    assert {r["source"] for r in body["rounds"]} == {"unavailable"}
    assert len(calls) == 1


def test_undecodable_account_is_unavailable(client, chain, make_round) -> None:  # noqa: F811
    rid = make_round()
    address = tp.round_pda(PROGRAM_ID, SIGNER.pubkey(), tp.to_u64_id(rid))
    chain.accounts[str(address)] = b"\x00" * 120
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["source"] == "unavailable" and "decoded" in item["note"]


def test_authority_override_for_read_only_backend(client, make_round, monkeypatch) -> None:
    from config import settings
    from tests.test_chain_and_limits import FakeChain

    rid = make_round()
    fake = FakeChain()
    fake.set_round(rid, status=0, raised=0, target=5000)
    monkeypatch.setattr(settings, "solana_program_id", str(PROGRAM_ID))
    monkeypatch.setattr(settings, "solana_authority_pubkey", str(SIGNER.pubkey()))
    monkeypatch.setattr(solana_service, "_fetch_account_data", fake.fetch)
    assert solana_service.is_ready is False  # no signer at all
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["source"] == "chain" and item["target_usd"] == 50.0
    body = client.get("/api/v1/impact/rounds").json()
    assert body["chain_configured"] is True and body["authority"] == str(SIGNER.pubkey())


def test_program_id_without_authority_explains(client, make_round, monkeypatch) -> None:
    from config import settings

    rid = make_round()
    monkeypatch.setattr(settings, "solana_program_id", str(PROGRAM_ID))
    body = client.get("/api/v1/impact/rounds").json()
    assert body["chain_configured"] is False and "authority" in body["note"]
    assert "SOLANA_AUTHORITY_PUBKEY" in _round(body, rid)["note"]


def test_chain_reads_are_cached_for_60_seconds(client, chain, make_round, monkeypatch) -> None:  # noqa: F811
    rid = make_round()
    chain.set_round(rid, status=0, raised=100, target=1000)
    calls = []
    real = chain.fetch

    def counting(address):
        calls.append(str(address))
        return real(address)

    now = [1000.0]
    monkeypatch.setattr(solana_service, "_fetch_account_data", counting)
    monkeypatch.setattr(impact_service.chain_cache, "clock", lambda: now[0])
    first = client.get(f"/api/v1/impact/rounds/{rid}").json()
    second = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert len(calls) == 1
    assert first["chain"]["cached"] is False and second["chain"]["cached"] is True
    now[0] += 61
    client.get(f"/api/v1/impact/rounds/{rid}")
    assert len(calls) == 2


# ── admin writes ─────────────────────────────────────────────────────────────
def test_writes_require_admin(client, make_round) -> None:
    rid = make_round(released=(1,))
    assert client.post(f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_hash": "abc"}).status_code == 403
    assert client.post(f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 1, "post_score": 2}).status_code == 403


def test_write_validation_and_conflicts(client, admin_token, make_round) -> None:
    h = {"X-Admin-Token": admin_token}
    assert client.post("/api/v1/impact/rounds/round_nope/impact", json={"pre_score": 1, "post_score": 2}, headers=h).status_code == 404
    rid = make_round()  # nothing released yet
    assert client.post(f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_hash": "abc"}, headers=h).status_code == 409
    assert client.post(f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 1, "post_score": 2}, headers=h).status_code == 409
    assert client.post(f"/api/v1/impact/rounds/{rid}/progress-report", json={}, headers=h).status_code == 422
    assert client.post(f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_hash": "not valid!"}, headers=h).status_code == 422
    assert client.post(f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 101, "post_score": 2}, headers=h).status_code == 422
    assert client.post(f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": -1, "post_score": 2}, headers=h).status_code == 422


def test_mock_writes_are_mirrored_and_shown_as_unverified(client, admin_token, make_round) -> None:
    h = {"X-Admin-Token": admin_token}
    rid = make_round(released=(1,))
    res = client.post(
        f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_url": "https://example.org/q1.pdf"}, headers=h
    )
    assert res.status_code == 201, res.text
    rep = res.json()
    assert rep["record_type"] == "mock" and rep["on_chain"] is False and rep["explorer_url"] is None
    assert rep["report_hash"] == hashlib.sha256(b"https://example.org/q1.pdf").hexdigest()
    # One report per released tranche, as in the program.
    again = client.post(f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_hash": "abc"}, headers=h)
    assert again.status_code == 409

    res = client.post(f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 20, "post_score": 35}, headers=h)
    assert res.status_code == 201 and res.json()["record_type"] == "mock"

    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["source"] == "database"
    assert item["progress_reports"]["count"] == 1
    entry = item["progress_reports"]["reports"][0]
    assert entry["report_url"] == "https://example.org/q1.pdf" and entry["origin"] == "app"
    assert item["impact"]["recorded"] is True and item["impact"]["verified_on_chain"] is False
    assert (item["impact"]["pre_score"], item["impact"]["post_score"], item["impact"]["change"]) == (20, 35, 15)


def test_progress_report_via_program(client, admin_token, chain, make_round) -> None:  # noqa: F811
    rid = make_round(released=(1,))
    chain.set_round(rid, status=2, raised=1000, released=(True, False, False), reports=0)
    client.get(f"/api/v1/impact/rounds/{rid}")  # warm the cache
    res = client.post(
        f"/api/v1/impact/rounds/{rid}/progress-report",
        json={"report_hash": "b" * 64, "report_url": "https://example.org/r.pdf"},
        headers={"X-Admin-Token": admin_token},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["record_type"] == "program" and body["report_number"] == 1 and body["on_chain"] is True
    assert body["explorer_url"].startswith("https://explorer.solana.com/tx/Sig")
    (ix,) = chain.sent[-1]
    assert ix.program_id == PROGRAM_ID
    assert bytes(ix.data) == tp.DISCRIMINATORS["submit_progress_report"] + struct.pack("<I", 64) + b"b" * 64
    # The chain now holds the report; the write dropped the cached read.
    chain.set_round(rid, status=2, raised=1000, released=(True, False, False), reports=1, report="b" * 64)
    item = client.get(f"/api/v1/impact/rounds/{rid}").json()
    assert item["chain"]["cached"] is False
    reports = item["progress_reports"]["reports"]
    assert len(reports) == 1 and reports[0]["origin"] == "app" and reports[0]["report_number"] == 1
    assert reports[0]["report_url"] == "https://example.org/r.pdf"


def test_progress_report_falls_back_to_memo_when_chain_refuses(client, admin_token, chain, make_round) -> None:  # noqa: F811
    rid = make_round(released=(1,))
    chain.set_round(rid, status=1, raised=1000)  # funded, not deploying on chain
    res = client.post(
        f"/api/v1/impact/rounds/{rid}/progress-report", json={"report_hash": "abc"}, headers={"X-Admin-Token": admin_token}
    )
    body = res.json()
    assert body["record_type"] == "memo" and body["fallback_reason"] == "round_funded_on_chain_needs_deploying"
    (memo_ix,) = chain.sent[-1]
    memo = json.loads(bytes(memo_ix.data))
    assert memo == {"app": "threshold", "v": 1, "kind": "progress_report", "round_id": rid, "report_hash": "abc"}


def test_record_impact_via_program(client, admin_token, chain, make_round) -> None:  # noqa: F811
    rid = make_round(released=(1,))
    chain.set_round(rid, status=2, raised=1000, released=(True, False, False))
    res = client.post(
        f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 40, "post_score": 62}, headers={"X-Admin-Token": admin_token}
    )
    assert res.status_code == 201 and res.json()["record_type"] == "program"
    (ix,) = chain.sent[-1]
    assert bytes(ix.data) == tp.DISCRIMINATORS["record_impact"] + bytes([40, 62])
    chain.set_round(rid, status=2, raised=1000, released=(True, False, False), pre=40, post=62)
    impact = client.get(f"/api/v1/impact/rounds/{rid}").json()["impact"]
    assert impact["verified_on_chain"] is True and impact["tx_hash"] == res.json()["tx_hash"]


def test_record_impact_memo_when_round_not_on_chain(client, admin_token, memo_only, make_round) -> None:  # noqa: F811
    rid = make_round(released=(1,))
    res = client.post(
        f"/api/v1/impact/rounds/{rid}/impact", json={"pre_score": 10, "post_score": 12}, headers={"X-Admin-Token": admin_token}
    )
    body = res.json()
    assert body["record_type"] == "memo" and body["on_chain"] is True
    memo = json.loads(bytes(memo_only.sent[-1][0].data))
    assert memo["kind"] == "impact" and memo["pre_score"] == 10 and memo["post_score"] == 12


def test_impact_routes_in_openapi(client) -> None:
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    for p in (
        "/api/v1/impact/rounds",
        "/api/v1/impact/rounds/{round_id}",
        "/api/v1/impact/rounds/{round_id}/progress-report",
        "/api/v1/impact/rounds/{round_id}/impact",
    ):
        assert p in paths
