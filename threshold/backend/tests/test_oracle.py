"""Parametric payout triggers: Python instruction builders (checked against the
Node client's bytes), the oracle's decisions, the ingestion hook and the API.

No network: RPC reads and sends are replaced with fakes that serve encoded
accounts, and the session client's data comes from the ingestion fixtures.
"""
from __future__ import annotations

import hashlib
import json
import struct
from datetime import datetime, timezone
from pathlib import Path

import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from sqlalchemy import create_engine, text

from config import settings
from services import oracle
from services import solana_service as sol
from services import threshold_program as tp

IDL_PATH = Path(__file__).resolve().parents[2] / "blockchain" / "idl" / "threshold_fund.json"
PROGRAM_ID = Pubkey.from_string("Fg6PaFpoGXkYsidMpWxTWqkZUNkqYt6M8oR9P4K6qS11")
AUTHORITY = Keypair.from_seed(bytes(range(1, 33)))
NGO = Keypair.from_seed(bytes([7] * 32)).pubkey()
ORACLE = Keypair.from_seed(bytes([9] * 32))
USDC = Pubkey.from_string("4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU")
HASH = hashlib.sha256(b"readings").digest()
ROUND_PDA = Pubkey.from_string("DC1BrT4hqrE8ySArAqfezgocEojJ36vSzadAV7RNuoKU")

# Printed by the Node client (blockchain/client/interact.js) for the same inputs.
NODE = {
    "oracle": "J2xccRtuG43drESLYznHhLhQkLTdfepcKYbiQ9BsJVaf",
    "trigger": "BNqg9KgaDB3scvnBpVxiyvRHjNk7JXD7ZTchwfpGVfo2",
    "escrow": "7C1Kz5UqeQQubPA84ZvQC4QcqeQBX7YoGDAqorbUYyc2",
    "ngo_ata": "8EiF91LJfbatqHRY3k2jp8dwrFY3yDQeEovpMDZnpJiP",
    "set": (
        "88a37b23f1818f5f0000200300000000000000f2052a010000003b442cb3912157f13a933d0134282d032b5ffecd01a2"
        "dbf1b7790608df002ea7ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea691446d22cfd1724385aa0"
        "c75b64fb78cd602fa1d991fdebf76b13c58ed702eac835e9f618"
    ),
    "release": (
        "00af6f0970fcc57a2c03000000000000009b356b00000000303d03f701f0908231d07f2adba99525d62792316f5d4feba7"
        "88f7a14431427c"
    ),
}


def _metas(ix):
    return [[str(a.pubkey), a.is_signer, a.is_writable] for a in ix.accounts]


# ── builders and encodings ─────────────────────────────────────────────────
def test_pdas_and_token_accounts_match_node() -> None:
    assert str(ORACLE.pubkey()) == NODE["oracle"]
    trigger = tp.trigger_pda(PROGRAM_ID, ROUND_PDA, 0)
    assert str(trigger) == NODE["trigger"]
    assert str(tp.associated_token_address(trigger, USDC)) == NODE["escrow"]
    assert str(tp.associated_token_address(NGO, USDC)) == NODE["ngo_ata"]
    assert tp.trigger_pda(PROGRAM_ID, ROUND_PDA, 1) != trigger


def test_set_trigger_matches_node() -> None:
    ix, pda = tp.set_trigger_ix(
        PROGRAM_ID, AUTHORITY.pubkey(), ROUND_PDA, trigger_index=0, metric_id=0, threshold=800,
        tranche_amount=5_000_000_000, mint=USDC, ngo_wallet=NGO, oracle_authority=ORACLE.pubkey(),
    )
    assert bytes(ix.data).hex() == NODE["set"]
    assert str(pda) == NODE["trigger"]
    assert _metas(ix) == [
        [str(ROUND_PDA), False, False],
        [NODE["trigger"], False, True],
        [str(AUTHORITY.pubkey()), True, True],
        ["11111111111111111111111111111111", False, False],
    ]


def test_release_on_trigger_matches_node() -> None:
    ix = tp.release_on_trigger_ix(
        PROGRAM_ID, ORACLE.pubkey(), ROUND_PDA, trigger_index=0, observed_value=812,
        observation_date=1_798_675_200, data_hash=HASH, mint=USDC, ngo_wallet=NGO,
    )
    assert bytes(ix.data).hex() == NODE["release"]
    assert _metas(ix) == [
        [str(ROUND_PDA), False, False],
        [NODE["trigger"], False, True],
        [NODE["oracle"], True, False],
        [NODE["escrow"], False, True],
        [NODE["ngo_ata"], False, True],
        [str(tp.TOKEN_PROGRAM_ID), False, False],
    ]
    create = tp.create_ata_idempotent_ix(ORACLE.pubkey(), NGO, USDC)
    assert bytes(create.data) == b"\x01"
    assert create.program_id == tp.ASSOCIATED_TOKEN_PROGRAM_ID
    assert _metas(create)[:3] == [[NODE["oracle"], True, True], [NODE["ngo_ata"], False, True], [str(NGO), False, False]]


def test_builder_input_validation() -> None:
    kwargs = dict(trigger_index=0, metric_id=0, threshold=800, tranche_amount=1, mint=USDC, ngo_wallet=NGO, oracle_authority=ORACLE.pubkey())
    for bad in ({"trigger_index": 4}, {"metric_id": 9}, {"tranche_amount": 0}, {"threshold": 2**63}):
        with pytest.raises(ValueError):
            tp.set_trigger_ix(PROGRAM_ID, AUTHORITY.pubkey(), ROUND_PDA, **{**kwargs, **bad})
    with pytest.raises(ValueError):
        tp.release_on_trigger_ix(PROGRAM_ID, ORACLE.pubkey(), ROUND_PDA, trigger_index=0, observed_value=1,
                                 observation_date=1, data_hash=b"short", mint=USDC, ngo_wallet=NGO)


@pytest.mark.skipif(not IDL_PATH.exists(), reason="blockchain/idl not present (backend-only checkout)")
def test_trigger_account_and_args_match_idl() -> None:
    idl = json.loads(IDL_PATH.read_text())
    accounts = {a["name"]: bytes(a["discriminator"]) for a in idl["accounts"]}
    assert accounts["RoundTrigger"] == tp.ROUND_TRIGGER_ACCOUNT_DISCRIMINATOR
    fields = [f["name"] for f in next(t for t in idl["types"] if t["name"] == "RoundTrigger")["type"]["fields"]]
    assert fields == [
        "bump", "funding_round", "trigger_index", "metric_id", "threshold", "tranche_amount", "mint",
        "ngo_wallet", "oracle_authority", "set_at", "released", "released_at", "observed_value",
        "observation_date", "data_hash",
    ]
    args = {ix["name"]: [a["name"] for a in ix["args"]] for ix in idl["instructions"]}
    assert args["release_on_trigger"] == ["observed_value", "observation_date", "data_hash"]


def test_fixed_point_and_day_start() -> None:
    assert tp.to_fixed_point(8) == 800
    assert tp.to_fixed_point(8.25) == 825
    assert tp.to_fixed_point(0.285) == 29
    assert tp.to_fixed_point(-1.5) == -150
    assert tp.from_fixed_point(825) == 8.25
    assert tp.day_start(1_798_675_200 + 3_600) == 1_798_675_200
    assert oracle.observation_unix("2026-12-31") == 1_798_675_200
    assert oracle.usdc_to_base_units(5000) == 5_000_000_000
    with pytest.raises(ValueError):
        oracle.usdc_to_base_units(0.0000001)


def encode_trigger(*, released: bool = False, tranche: int = 5_000_000_000, set_at: int = 1_790_000_000,
                   oracle_key: Pubkey = ORACLE.pubkey()) -> bytes:
    out = tp.ROUND_TRIGGER_ACCOUNT_DISCRIMINATOR + bytes([253]) + bytes(ROUND_PDA) + bytes([0, 0])
    out += struct.pack("<qQ", 800, tranche) + bytes(USDC) + bytes(NGO) + bytes(oracle_key)
    out += struct.pack("<q", set_at) + bytes([1 if released else 0]) + struct.pack("<qqq", 0, 0, 0) + bytes(32)
    return out


def encode_token_account(mint: Pubkey, owner: Pubkey, amount: int, state: int = 1) -> bytes:
    data = bytearray(165)
    data[0:32] = bytes(mint)
    data[32:64] = bytes(owner)
    data[64:72] = struct.pack("<Q", amount)
    data[108] = state
    return bytes(data)


def test_decode_round_trigger_and_token_balance() -> None:
    state = tp.decode_round_trigger(encode_trigger())
    assert state.funding_round == str(ROUND_PDA)
    assert (state.threshold, state.tranche_amount, state.released) == (800, 5_000_000_000, False)
    assert state.ngo_wallet == str(NGO) and state.oracle_authority == NODE["oracle"]
    assert state.data_hash == "00" * 32
    with pytest.raises(ValueError):
        tp.decode_round_trigger(b"\x00" * 220)
    trig = Pubkey.from_string(NODE["trigger"])
    assert tp.token_account_amount(encode_token_account(USDC, trig, 7), USDC, trig) == 7
    assert tp.token_account_amount(encode_token_account(USDC, NGO, 7), USDC, trig) is None
    assert tp.token_account_amount(encode_token_account(USDC, trig, 7, state=2), USDC, trig) is None
    assert tp.token_account_amount(None, USDC, trig) is None


def test_reading_fingerprint_is_canonical_sha256() -> None:
    reading = {"region_id": "great_barrier_reef", "metric": "dhw", "date": "2026-11-29", "value": 6.0, "source": "noaa_crw:x"}
    canonical = '{"date":"2026-11-29","metric":"dhw","region_id":"great_barrier_reef","source":"noaa_crw:x","value":6.0}'
    assert oracle.reading_fingerprint(reading) == hashlib.sha256(canonical.encode()).hexdigest()
    assert oracle.reading_fingerprint({**reading, "fetched_at": "later"}) == oracle.reading_fingerprint(reading)


def test_devnet_check_reuses_the_hostname_rule() -> None:
    assert oracle.rpc_is_devnet("https://api.devnet.solana.com")
    assert oracle.rpc_is_devnet("https://devnet.helius-rpc.com/?api-key=x")
    assert not oracle.rpc_is_devnet("https://api.mainnet-beta.solana.com")
    assert not oracle.rpc_is_devnet("https://mainnet.example.com/?tag=devnet")
    assert not oracle.rpc_is_devnet("http://127.0.0.1:8899")  # local validators are not devnet


# ── oracle decisions on a private database ─────────────────────────────────
@pytest.fixture
def eng(tmp_path, monkeypatch):
    from database import init_db

    e = create_engine(f"sqlite:///{tmp_path / 'oracle.db'}", future=True)
    init_db(e)
    with e.begin() as conn:
        conn.execute(text(
            "INSERT INTO regions (id, name, lat, lon, primary_threat, alert_level) "
            "VALUES ('reef', 'Test Reef', -18.0, 147.0, 'thermal', 'high')"
        ))
        conn.execute(text(
            "INSERT INTO funding_rounds (id, region_id, title, target_amount, raised_amount, status, deadline) "
            "VALUES ('round_reef', 'reef', 'Reef heat response', 10000, 0, 'active', '2027-06-01')"
        ))
    for name, value in {"oracle_keypair": "", "solana_program_id": "", "solana_authority_pubkey": "",
                        "solana_rpc_url": "https://api.devnet.solana.com"}.items():
        monkeypatch.setattr(settings, name, value)
    return e


def add_reading(e, day: str, dhw, score=None, source="noaa_crw:test"):
    with e.begin() as conn:
        conn.execute(
            text("INSERT INTO region_features (region_id, date, dhw_current, threshold_proximity_score, source) "
                 "VALUES ('reef', :d, :dhw, :score, :src)"),
            {"d": day, "dhw": dhw, "score": score, "src": source},
        )


def add_trigger(e, *, threshold=8.0, metric="dhw", created="2026-11-01T00:00:00+00:00", on_chain=False, oracle_key=None):
    trigger = oracle.upsert_trigger(
        e, round_id="round_reef", trigger_index=0, metric=metric, threshold=threshold, tranche_usdc=5000,
        ngo_wallet=str(NGO), ngo_name="Reef NGO", oracle_authority=oracle_key or NODE["oracle"],
    )
    with e.begin() as conn:
        conn.execute(text("UPDATE round_triggers SET created_at = :c, set_tx = :tx, set_at = :sa"),
                     {"c": created, "tx": "SetSig111" if on_chain else None, "sa": created if on_chain else None})
    return trigger


def decisions(e):
    return [(c["decision"], c["reason"]) for c in oracle.list_checks(e, "round_reef")]


def test_no_data_below_and_before_trigger(eng) -> None:
    add_trigger(eng)
    assert oracle.run_oracle(eng)["decisions"] == {"no_data": 1}
    add_reading(eng, "2026-10-30", 9.5)
    oracle.run_oracle(eng)
    assert decisions(eng)[0] == ("before_trigger", "the latest reading is older than the trigger")
    add_reading(eng, "2026-11-20", 7.99)
    oracle.run_oracle(eng)
    check = oracle.list_checks(eng, "round_reef")[0]
    assert check["decision"] == "below_threshold"
    assert check["observed_value"] == 7.99 and check["observation_date"] == "2026-11-20" and check["threshold"] == 8.0
    expected = oracle.reading_fingerprint({"region_id": "reef", "metric": "dhw", "date": "2026-11-20", "value": 7.99, "source": "noaa_crw:test"})
    assert check["data_hash"] == expected
    # The newest non-null reading wins; a later row without DHW is skipped.
    add_reading(eng, "2026-11-21", None, score=9.0)
    assert oracle.latest_reading(eng.connect(), "reef", "dhw")["date"] == "2026-11-20"


def test_crossing_without_signer_is_would_release(eng) -> None:
    add_trigger(eng)
    add_reading(eng, "2026-11-25", 8.0)  # exactly at the threshold counts
    result = oracle.run_oracle(eng)
    assert result["decisions"] == {"would_release": 1}
    reason = decisions(eng)[0][1]
    assert "program_not_configured" in reason and "oracle_keypair_not_set" in reason and "trigger_not_on_chain" in reason


def test_mainnet_rpc_never_sends(eng, monkeypatch) -> None:
    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(settings, "oracle_keypair", json.dumps(list(bytes(ORACLE))))
    monkeypatch.setattr(oracle, "_send_signed", lambda *a: pytest.fail("must not send off devnet"))
    add_trigger(eng, on_chain=True)
    add_reading(eng, "2026-11-25", 9.0)
    oracle.run_oracle(eng)
    assert decisions(eng)[0][0] == "would_release"
    assert "cluster_not_devnet" in decisions(eng)[0][1]


@pytest.fixture
def chain(eng, monkeypatch):
    """Program, authority and oracle configured on devnet; RPC reads served from `accounts`."""
    monkeypatch.setattr(settings, "solana_program_id", str(PROGRAM_ID))
    monkeypatch.setattr(settings, "solana_authority_pubkey", str(AUTHORITY.pubkey()))
    monkeypatch.setattr(settings, "oracle_keypair", json.dumps(list(bytes(ORACLE))))
    round_pda = tp.round_pda(PROGRAM_ID, AUTHORITY.pubkey(), tp.to_u64_id("round_reef"))
    trigger = tp.trigger_pda(PROGRAM_ID, round_pda, 0)
    escrow = tp.associated_token_address(trigger, USDC)
    accounts = {str(trigger): encode_trigger(), str(escrow): encode_token_account(USDC, trigger, 5_000_000_000)}
    monkeypatch.setattr(sol.solana_service, "_fetch_account_data", lambda address: accounts.get(str(address)))
    sent = []

    def fake_send(keypair, instructions):
        sent.append((keypair, instructions))
        return "ReleaseSig111"

    monkeypatch.setattr(oracle, "_send_signed", fake_send)
    return {"accounts": accounts, "sent": sent, "round_pda": round_pda, "trigger": trigger, "escrow": escrow}


def test_crossing_on_devnet_sends_release_once(eng, chain) -> None:
    add_trigger(eng, on_chain=True)
    add_reading(eng, "2026-11-25", 8.4, source="noaa_crw:gbr")
    result = oracle.run_oracle(eng)
    assert result["decisions"] == {"sent": 1}
    check = oracle.list_checks(eng, "round_reef")[0]
    assert check["tx_signature"] == "ReleaseSig111"
    assert check["explorer_url"] == "https://explorer.solana.com/tx/ReleaseSig111?cluster=devnet"

    keypair, (create_ix, release_ix) = chain["sent"][0]
    assert keypair.pubkey() == ORACLE.pubkey()
    assert create_ix.program_id == tp.ASSOCIATED_TOKEN_PROGRAM_ID
    assert bytes(release_ix.data[:8]) == tp.DISCRIMINATORS["release_on_trigger"]
    value, obs_date = struct.unpack("<qq", bytes(release_ix.data[8:24]))
    assert (value, obs_date) == (840, oracle.observation_unix("2026-11-25"))
    assert bytes(release_ix.data[24:]).hex() == check["data_hash"]
    assert [str(a.pubkey) for a in release_ix.accounts][:4] == [
        str(chain["round_pda"]), str(chain["trigger"]), NODE["oracle"], str(chain["escrow"]),
    ]
    # Sent is not paid: the trigger stays open until its account says released.
    trigger = oracle.get_trigger(eng, "round_reef", 0)
    assert not trigger["released"] and trigger["release_tx"] == "ReleaseSig111"
    chain["accounts"][str(chain["trigger"])] = encode_trigger(released=True)
    assert oracle.run_oracle(eng)["decisions"] == {"already_released": 1}
    trigger = oracle.get_trigger(eng, "round_reef", 0)
    assert trigger["released"] and trigger["release_tx"] == "ReleaseSig111"
    # Released triggers are not checked again, and nothing was sent twice.
    assert oracle.run_oracle(eng)["checked"] == 0
    assert len(chain["sent"]) == 1


def test_release_blockers_on_chain(eng, chain) -> None:
    add_trigger(eng, on_chain=True)
    add_reading(eng, "2026-11-25", 9.0)
    chain["accounts"][str(chain["escrow"])] = encode_token_account(USDC, chain["trigger"], 1_000)
    oracle.run_oracle(eng)
    assert decisions(eng)[0] == ("would_release", "escrow_underfunded (holds 1000 of 5000000000 base units)")
    del chain["accounts"][str(chain["trigger"])]
    oracle.run_oracle(eng)
    assert decisions(eng)[0] == ("would_release", "trigger_account_missing_on_chain")
    chain["accounts"][str(chain["trigger"])] = encode_trigger(released=True)
    oracle.run_oracle(eng)
    assert decisions(eng)[0][0] == "already_released"
    assert oracle.get_trigger(eng, "round_reef", 0)["released"] is True
    assert chain["sent"] == []


def test_wrong_oracle_key_and_send_failure(eng, chain, monkeypatch) -> None:
    add_trigger(eng, on_chain=True, oracle_key=str(AUTHORITY.pubkey()))
    add_reading(eng, "2026-11-25", 9.0)
    oracle.run_oracle(eng)
    assert "oracle_keypair_does_not_match_trigger" in decisions(eng)[0][1]

    with eng.begin() as conn:
        conn.execute(text("UPDATE round_triggers SET oracle_authority = :o"), {"o": NODE["oracle"]})

    def boom(keypair, instructions):
        raise RuntimeError("blockhash not found")

    monkeypatch.setattr(oracle, "_send_signed", boom)
    oracle.run_oracle(eng)
    assert decisions(eng)[0] == ("failed", "rpc_error: RuntimeError")
    assert oracle.get_trigger(eng, "round_reef", 0)["released"] is False


def test_trigger_locked_once_on_chain(eng) -> None:
    add_trigger(eng, on_chain=True)
    with pytest.raises(oracle.TriggerLocked):
        add_trigger(eng)
    with pytest.raises(oracle.TriggerLocked):
        oracle.delete_trigger(eng, "round_reef", 0)


def test_send_set_trigger_needs_devnet_signer(eng) -> None:
    from services.solana_service import ChainNotConfigured

    add_trigger(eng)
    with pytest.raises(ChainNotConfigured):
        oracle.send_set_trigger(eng, "round_reef", 0)
    with pytest.raises(LookupError):
        oracle.send_set_trigger(eng, "round_reef", 3)


def test_ingestion_runs_the_oracle(client, monkeypatch) -> None:
    """run_ingestion calls the oracle after the rescore and reports it."""
    from database import engine
    from ingest import runner

    calls = []
    monkeypatch.setattr("services.oracle.run_oracle_safely", lambda e: calls.append(e) or {"checked": 0, "decisions": {}, "checks": []})
    monkeypatch.setattr(runner, "collect", lambda **kw: runner.Collected(fetched_at=datetime.now(timezone.utc).isoformat()))
    result = runner.run_ingestion(engine)
    assert calls == [engine]
    assert result["triggers"] == {"checked": 0, "decisions": {}, "checks": []}


def test_oracle_safely_never_raises(monkeypatch) -> None:
    monkeypatch.setattr(oracle, "run_oracle", lambda e: (_ for _ in ()).throw(RuntimeError("x")))
    assert oracle.run_oracle_safely(None) == {"error": "RuntimeError"}


# ── API ────────────────────────────────────────────────────────────────────
ROUND = "round_great_barrier_reef"
BODY = {"metric": "dhw", "threshold": 4, "tranche_usdc": 2500, "ngo_wallet": str(NGO), "ngo_name": "Reef Response NGO"}


@pytest.fixture
def clean_triggers():
    from database import engine

    oracle.ensure_tables(engine)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM round_triggers"))
        conn.execute(text("DELETE FROM trigger_checks"))
    yield engine
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM round_triggers"))
        conn.execute(text("DELETE FROM trigger_checks"))


def test_admin_trigger_endpoints_need_a_token(client, clean_triggers) -> None:
    assert client.put(f"/api/v1/admin/triggers/{ROUND}/0", json=BODY).status_code == 403
    assert client.post("/api/v1/admin/triggers/check").status_code == 403
    assert client.post(f"/api/v1/admin/triggers/{ROUND}/0/chain").status_code == 403
    assert client.delete(f"/api/v1/admin/triggers/{ROUND}/0").status_code == 403


def test_trigger_api_flow(client, admin_token, clean_triggers) -> None:
    h = {"X-Admin-Token": admin_token}
    assert client.put("/api/v1/admin/triggers/round_nope/0", json=BODY, headers=h).status_code == 404
    assert client.put(f"/api/v1/admin/triggers/{ROUND}/0", json={**BODY, "ngo_wallet": "nope"}, headers=h).status_code == 422
    assert client.put(f"/api/v1/admin/triggers/{ROUND}/4", json=BODY, headers=h).status_code == 422
    assert client.put(f"/api/v1/admin/triggers/{ROUND}/0", json={**BODY, "metric": "rain"}, headers=h).status_code == 422

    put = client.put(f"/api/v1/admin/triggers/{ROUND}/0", json=BODY, headers=h)
    assert put.status_code == 200
    view = put.json()
    assert view["metric"] == "dhw" and view["threshold"] == 4 and view["tranche_base_units"] == 2_500_000_000
    assert view["mint"] == settings.solana_usdc_mint and view["on_chain"] is False
    assert view["oracle_authority"] is None  # no ORACLE_KEYPAIR in tests
    assert view["latest_reading"]["value"] is not None and view["crossed"] is True
    assert view["region_id"] == "great_barrier_reef"

    # Created today, so the stored reading (older) does not count yet.
    run = client.post("/api/v1/admin/triggers/check", headers=h).json()
    assert run["decisions"] == {"before_trigger": 1}
    with clean_triggers.begin() as conn:
        conn.execute(text("UPDATE round_triggers SET created_at = '2020-01-01T00:00:00+00:00'"))
    run = client.post("/api/v1/admin/triggers/check", headers=h).json()
    assert run["decisions"] == {"would_release": 1}

    detail = client.get(f"/api/v1/triggers/rounds/{ROUND}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["sending_enabled"] is False and body["cluster"] == "devnet"
    assert len(body["triggers"]) == 1 and len(body["checks"]) == 2
    assert body["checks"][0]["decision"] == "would_release"
    assert "oracle_keypair_not_set" in body["checks"][0]["reason"]
    assert body["checks"][0]["explorer_url"] is None
    assert client.get("/api/v1/triggers/rounds/round_nope").status_code == 404

    listed = client.get("/api/v1/triggers").json()
    assert [t["round_id"] for t in listed["triggers"]] == [ROUND]
    assert client.get("/api/v1/triggers/").status_code == 200
    checks = client.get(f"/api/v1/triggers/checks?round_id={ROUND}&limit=1").json()["checks"]
    assert len(checks) == 1
    assert client.get("/api/v1/triggers/checks?limit=0").status_code == 422

    # Not configured for devnet writes in tests.
    chain = client.post(f"/api/v1/admin/triggers/{ROUND}/0/chain", headers=h)
    assert chain.status_code == 409
    assert client.post(f"/api/v1/admin/triggers/{ROUND}/2/chain", headers=h).status_code == 404

    # Once on chain the trigger is fixed.
    with clean_triggers.begin() as conn:
        conn.execute(text("UPDATE round_triggers SET set_tx = 'SetSig'"))
    assert client.put(f"/api/v1/admin/triggers/{ROUND}/0", json=BODY, headers=h).status_code == 409
    assert client.delete(f"/api/v1/admin/triggers/{ROUND}/0", headers=h).status_code == 409
    with clean_triggers.begin() as conn:
        conn.execute(text("UPDATE round_triggers SET set_tx = NULL"))
    assert client.delete(f"/api/v1/admin/triggers/{ROUND}/0", headers=h).json()["status"] == "deleted"
    assert client.delete(f"/api/v1/admin/triggers/{ROUND}/0", headers=h).status_code == 404
