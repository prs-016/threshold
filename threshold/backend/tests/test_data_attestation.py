"""Data fingerprints: canonical rows, Merkle trees, ingestion attestations, proofs and the devnet memo."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from services import data_attestation as da

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify_data.py"


# ---------------------------------------------------------------------------
# Canonical form and hashing (vectors shared with frontend/src/utils/attestation.test.js)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value, expected",
    [
        (27.95, "27.950000"),
        (0.0078125, "0.007812"),   # exact binary tie: half to even
        (0.0234375, "0.023438"),   # exact binary tie: half to even (rounds up to the even digit)
        (-0.0, "0.000000"),
        (-0.0000001, "0.000000"),  # rounds to zero, no minus sign
        (-1.5, "-1.500000"),
        (412.34, "412.340000"),
        (3, "3.000000"),
        (None, "null"),
        (float("nan"), "null"),
        (float("inf"), "null"),
    ],
)
def test_format_number(value, expected):
    assert da.format_number(value) == expected


def test_canonical_row_and_vectors():
    canon = da.canonical_row("noaa_crw", "great_barrier_reef", "2026-11-01T00:00:00",
                             {"sst_c": 27.95, "sst_anomaly": 0.42, "hotspot": 0.0, "dhw_current": 1.1,
                              "bleaching_alert_level": None},
                             da.SPECS["noaa_crw"].columns)
    assert canon == (
        '{"bleaching_alert_level":null,"date":"2026-11-01","dhw_current":1.100000,"hotspot":0.000000,'
        '"region_id":"great_barrier_reef","source":"noaa_crw","sst_anomaly":0.420000,"sst_c":27.950000}'
    )
    leaf = da.leaf_hash(canon)
    assert leaf == hashlib.sha256(b"\x00" + canon.encode()).digest()
    assert leaf.hex() == "41513354d666bb39e127b55182dbbc108331faee84a7dcc0a446338f2616ee93"
    summary = da.canonical_summary("noaa_crw", "great_barrier_reef", leaf.hex(), 1)
    assert summary == ('{"region_id":"great_barrier_reef","root":"' + leaf.hex() + '","row_count":1,"source":"noaa_crw"}')
    assert da.run_leaf_hash(summary).hex() == "7d544a0d43973da992c52a53a285fcb1f58ba511f54e4383e5f9b5aa87a4edf5"
    abc = [da.leaf_hash(x) for x in "abc"]
    assert abc[0].hex() == "022a6979e6dab7aa5ae4c3e5e45f7e977112a7e63593820dbec1ec738a24f93c"
    assert da.merkle_root(abc).hex() == "36642e73c2540ab121e3a6bf9545b0a24982cd830eb13d3cd19de3ce6c021ec1"
    with pytest.raises(ValueError):
        da.canonical_row('bad"source', "r", "2026-01-01", {}, ())


def _leaves(n):
    return [da.leaf_hash(f'{{"i":{i}}}') for i in range(n)]


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 8, 13])
def test_merkle_proofs_verify_for_every_leaf(n):
    leaves = _leaves(n)
    root = da.merkle_root(leaves)
    for i in range(n):
        proof = da.merkle_proof(leaves, i)
        assert da.root_from_proof(leaves[i], proof) == root
        if proof:  # a wrong sibling or side breaks it
            bad = [dict(proof[0], hash="00" * 32)] + proof[1:]
            assert da.root_from_proof(leaves[i], bad) != root


def test_merkle_shape_is_carry_up_not_duplicate():
    a, b, c = _leaves(3)
    assert da.merkle_root([a]) == a
    assert da.merkle_root([a, b, c]) == da.node_hash(da.node_hash(a, b), c)
    # Duplicating the last leaf (Bitcoin style) gives a different root, so [a,b,c] != [a,b,c,c].
    assert da.merkle_root([a, b, c]) != da.merkle_root([a, b, c, c])
    with pytest.raises(ValueError):
        da.merkle_root([])


def test_domain_separation():
    x = "{}"
    assert da.leaf_hash(x) != da.run_leaf_hash(x)
    a, b = _leaves(2)
    assert da.node_hash(a, b) != hashlib.sha256(a + b).digest()


def test_root_from_proof_rejects_bad_input():
    leaf = _leaves(1)[0]
    with pytest.raises(ValueError):
        da.root_from_proof(leaf, [{"side": "up", "hash": "00" * 32}])
    with pytest.raises(ValueError):
        da.root_from_proof(leaf, [{"side": "left", "hash": "xyz"}])
    with pytest.raises(ValueError):
        da.root_from_proof(leaf, [{"side": "left", "hash": "00" * 32}] * (da.MAX_PROOF_STEPS + 1))


# ---------------------------------------------------------------------------
# attest_run on its own database
# ---------------------------------------------------------------------------
@pytest.fixture
def own_engine():
    from database import init_db

    eng = create_engine(f"sqlite:///{tempfile.mkdtemp()}/att.db", future=True)
    init_db(eng)
    return eng


def _co2_run(eng, fetched_at="2026-12-01T00:00:00+00:00", values=((("2026-11-28"), 424.1), ("2026-11-29", 424.35))):
    with eng.begin() as conn:
        for day, ppm in values:
            conn.execute(
                text("INSERT INTO co2_daily (date, ppm, source, fetched_at) VALUES (:d, :p, 'noaa_gml_co2_mlo', :t) "
                     "ON CONFLICT (date) DO UPDATE SET ppm = excluded.ppm, fetched_at = excluded.fetched_at"),
                {"d": day, "p": ppm, "t": fetched_at},
            )
    return SimpleNamespace(attempted={"noaa_gml_co2"}, fetched_at=fetched_at,
                           co2=[{"date": d, "ppm": p} for d, p in values])


class FakeSolana:
    def __init__(self, ready=True, fail=False):
        self.is_ready = ready
        self.fail = fail
        self.memos = []

    def _send_memo(self, memo):
        if self.fail:
            raise RuntimeError("rpc down")
        self.memos.append(memo)
        return "5" * 88


def test_attest_run_without_key_is_not_on_chain(own_engine):
    out = da.attest_run(own_engine, _co2_run(own_engine), solana=FakeSolana(ready=False))
    assert out["status"] == da.STATUS_NOT_ON_CHAIN and out["tx_signature"] is None
    assert out["attestations"] == 1 and out["rows"] == 2
    with own_engine.connect() as conn:
        run = da.get_run(conn)
        atts = da.run_attestations(conn, run["run_id"])
    assert run["explorer_url"] is None and run["on_chain"] is False
    assert atts[0]["source"] == "noaa_gml_co2" and atts[0]["region_id"] == "global"
    assert atts[0]["fetch_urls"] == ["https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.csv"]
    canon = [da.canonical_row("noaa_gml_co2", "global", d, {"ppm": p}, ("ppm",))
             for d, p in (("2026-11-28", 424.1), ("2026-11-29", 424.35))]
    root = da.merkle_root([da.leaf_hash(c) for c in canon]).hex()
    assert atts[0]["root"] == root
    assert run["run_root"] == da.merkle_root([da.run_leaf_hash(da.canonical_summary("noaa_gml_co2", "global", root, 2))]).hex()


def test_attest_run_writes_memo_on_devnet(own_engine):
    fake = FakeSolana()
    out = da.attest_run(own_engine, _co2_run(own_engine), solana=fake)
    assert out["status"] == da.STATUS_ON_CHAIN and out["tx_signature"] == "5" * 88
    memo = json.loads(fake.memos[0])
    assert memo == {"app": "threshold", "attestations": 1, "fetched_at": "2026-12-01T00:00:00+00:00",
                    "kind": "data_attestation", "rows": 2, "run_id": out["run_id"], "run_root": out["run_root"], "v": 1}
    assert len(fake.memos[0].encode()) < 566
    with own_engine.connect() as conn:
        run = da.get_run(conn, out["run_id"])
    assert run["explorer_url"] == f"https://explorer.solana.com/tx/{'5' * 88}?cluster=devnet"
    assert da.run_root_bytes(own_engine) == bytes.fromhex(out["run_root"])
    assert len(da.run_root_bytes(own_engine, out["run_id"])) == 32
    assert da.run_root_bytes(own_engine, "dr_unknown") is None


def test_attest_run_refuses_non_devnet_rpc(own_engine, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "solana_rpc_url", "https://api.mainnet-beta.solana.com")
    fake = FakeSolana()
    out = da.attest_run(own_engine, _co2_run(own_engine), solana=fake)
    assert out["status"] == da.STATUS_NOT_ON_CHAIN and fake.memos == []


def test_attest_run_rpc_failure_is_stored(own_engine):
    out = da.attest_run(own_engine, _co2_run(own_engine), solana=FakeSolana(fail=True))
    assert out["status"] == da.STATUS_RPC_FAILED and out["tx_signature"] is None


def test_nothing_stored_means_no_run(own_engine):
    data = SimpleNamespace(attempted={"noaa_gml_co2"}, fetched_at="2026-12-01T00:00:00+00:00", co2=[])
    assert da.attest_run(own_engine, data, solana=FakeSolana(ready=False))["run_id"] is None
    assert da.run_root_bytes(own_engine) is None


def test_old_runs_lose_rows_but_keep_roots(own_engine, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "attestation_keep_leaf_runs", 1)
    first = da.attest_run(own_engine, _co2_run(own_engine, "2026-12-01T00:00:00+00:00"), solana=FakeSolana(ready=False))
    second = da.attest_run(own_engine, _co2_run(own_engine, "2026-12-02T00:00:00+00:00"), solana=FakeSolana(ready=False))
    assert second["leaf_runs_pruned"] == 1
    with own_engine.connect() as conn:
        assert da.get_run(conn, first["run_id"])["run_root"] == first["run_root"]
        with pytest.raises(da.ProofError) as exc:
            da.build_proof(conn, "noaa_gml_co2", "global", "2026-11-28", first["run_id"])
        assert exc.value.status == 410
        assert da.build_proof(conn, "noaa_gml_co2", "global", "2026-11-28")["run"]["run_id"] == second["run_id"]


def test_attest_run_safely_never_raises(own_engine):
    assert da.attest_run_safely(own_engine, object())["status"] in ("error", "nothing_stored")


# ---------------------------------------------------------------------------
# API, after the real ingestion pipeline ran on the fixtures (conftest client)
# ---------------------------------------------------------------------------
def test_ingestion_creates_attestations(client):
    runs = client.get("/api/v1/attestations/runs").json()["items"]
    assert runs and runs[0]["status"] == da.STATUS_NOT_ON_CHAIN and runs[0]["explorer_url"] is None
    latest = client.get("/api/v1/attestations/runs/latest").json()
    assert latest["run_id"] == runs[0]["run_id"] and latest["run_root_recomputed_matches"] is True
    sources = {a["source"] for a in latest["attestations"]}
    assert {"noaa_crw", "noaa_gml_co2", "gdelt_doc"} <= sources
    assert sum(a["row_count"] for a in latest["attestations"]) == latest["row_count"]
    assert client.get(f"/api/v1/attestations/runs/{latest['run_id']}").json()["run_root"] == latest["run_root"]
    assert client.get("/api/v1/attestations/runs/dr_nope").status_code == 404

    listed = client.get("/api/v1/attestations", params={"source": "noaa_crw"}).json()
    assert listed["total"] >= 1 and all(a["source"] == "noaa_crw" for a in listed["items"])
    one = listed["items"][0]
    assert one["fetch_urls"] and one["fetch_urls"][0].startswith("https://coralreefwatch.noaa.gov/product/vs/data/")
    assert client.get(f"/api/v1/attestations/{one['id']}").json()["root"] == one["root"]
    rows = client.get(f"/api/v1/attestations/{one['id']}/rows").json()["rows"]
    assert len(rows) == one["row_count"]
    assert da.merkle_root([bytes.fromhex(r["leaf"]) for r in rows]).hex() == one["root"]
    assert client.get("/api/v1/attestations/nope").status_code == 404


def _crw_attestation(client):
    att = client.get("/api/v1/attestations", params={"source": "noaa_crw", "region": "great_barrier_reef"}).json()["items"][0]
    return att


def test_proof_and_verify_round_trip(client):
    att = _crw_attestation(client)
    proof = client.get("/api/v1/attestations/proof",
                       params={"source": "noaa_crw", "region": "great_barrier_reef", "date": att["date_to"]}).json()
    assert proof["root"] == att["root"] and proof["current_matches"] is True
    leaf = da.leaf_hash(proof["canonical"])
    assert leaf.hex() == proof["leaf"]
    assert da.root_from_proof(leaf, proof["proof"]).hex() == att["root"]
    assert da.root_from_proof(bytes.fromhex(proof["run_leaf"]), proof["run_proof"]).hex() == proof["run"]["run_root"]
    assert da.canonical_for("noaa_crw", "great_barrier_reef", att["date_to"], proof["current_values"]) == proof["canonical"]

    body = {"source": "noaa_crw", "region_id": "great_barrier_reef", "date": att["date_to"],
            "values": proof["values"], "proof": proof["proof"], "root": proof["root"], "run_proof": proof["run_proof"]}
    ok = client.post("/api/v1/attestations/verify", json=body).json()
    assert ok["valid"] is True and ok["root_matches"] is True and ok["run_root_matches"] is True
    assert ok["attestation_id"] == att["id"]
    pinned = client.post("/api/v1/attestations/verify", json={**body, "run_id": "dr_other"}).json()
    assert pinned["valid"] is False and pinned["attestation_id"] is None

    tampered = dict(body, values={**proof["values"], "sst_c": (proof["values"]["sst_c"] or 0) + 0.01})
    bad = client.post("/api/v1/attestations/verify", json=tampered).json()
    assert bad["valid"] is False and bad["root_matches"] is False

    by_text = client.post("/api/v1/attestations/verify", json={"canonical": proof["canonical"], "proof": proof["proof"]}).json()
    assert by_text["valid"] is True and by_text["computed_root"] == att["root"]
    assert client.post("/api/v1/attestations/verify", json={"proof": []}).status_code == 422
    assert client.post("/api/v1/attestations/verify",
                       json={"canonical": "{}", "proof": [{"side": "up", "hash": "00" * 32}]}).status_code == 422


def test_proof_errors(client):
    q = {"source": "noaa_crw", "region": "great_barrier_reef", "date": "1900-01-01"}
    assert client.get("/api/v1/attestations/proof", params=q).status_code == 404
    assert client.get("/api/v1/attestations/proof", params={**q, "source": "made_up"}).status_code == 404
    assert client.get("/api/v1/attestations/proof", params={**q, "date": "not-a-date"}).status_code == 422


def test_edited_reading_is_detected(client):
    from database import engine

    att = _crw_attestation(client)
    day = att["date_to"]
    with engine.begin() as conn:
        old = conn.execute(text("SELECT sst_c FROM region_features WHERE region_id = 'great_barrier_reef' AND date = :d"),
                           {"d": day}).scalar()
        conn.execute(text("UPDATE region_features SET sst_c = :v WHERE region_id = 'great_barrier_reef' AND date = :d"),
                     {"v": (old or 0) + 1.0, "d": day})
    try:
        proof = client.get("/api/v1/attestations/proof",
                           params={"source": "noaa_crw", "region": "great_barrier_reef", "date": day}).json()
        assert proof["current_matches"] is False
        now = da.canonical_for("noaa_crw", "great_barrier_reef", day, proof["current_values"])
        assert da.root_from_proof(da.leaf_hash(now), proof["proof"]).hex() != proof["root"]
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE region_features SET sst_c = :v WHERE region_id = 'great_barrier_reef' AND date = :d"),
                         {"v": old, "d": day})


def test_score_names_its_attestation_run(client):
    latest = client.get("/api/v1/attestations/runs/latest").json()
    score = client.get("/api/v1/regions/great_barrier_reef/score").json()
    ref = score["data_attestation"]
    assert ref["run_id"] == latest["run_id"] and ref["run_root"] == latest["run_root"]
    assert ref["run_url"] == f"/api/v1/attestations/runs/{latest['run_id']}"
    assert ref["on_chain"] is False and ref["explorer_url"] is None
    assert "threshold_proximity_score" in score  # existing fields unchanged


def test_attestation_reads_are_public_cors(client):
    r = client.get("/api/v1/attestations/runs", headers={"Origin": "https://ngo.example.org"})
    assert r.headers.get("access-control-allow-origin") == "*"
    from public_cors import is_public_path

    assert is_public_path("/api/v1/attestations/proof")
    assert is_public_path("/api/v1/attestations/dr_x.noaa_crw.great_barrier_reef/rows")
    assert not is_public_path("/api/v1/attestations/a/b/c")


# ---------------------------------------------------------------------------
# scripts/verify_data.py: standalone, no backend imports
# ---------------------------------------------------------------------------
def _load_script():
    spec = importlib.util.spec_from_file_location("verify_data_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_script_imports_no_backend_code():
    src = SCRIPT.read_text()
    for name in ("services", "ingest", "database", "config", "sys.path.insert"):
        assert f"from {name}" not in src and f"import {name}" not in src
    assert "sys.path.insert" not in src


def test_script_matches_backend_rules():
    vd = _load_script()
    for value in (27.95, 0.0078125, 0.0234375, -0.0, -1.5, None, float("nan")):
        assert vd.format_number(value) == da.format_number(value)
    canon = da.canonical_for("calcofi_bottle", "california_current", "2026-01-17",
                             {"o2_ml_l": 5.15, "nitrate_umol_l": 2.5, "nitrate_anomaly": None})
    assert vd.canonical_row("calcofi_bottle", "california_current", "2026-01-17", json.loads(canon),
                            da.SPECS["calcofi_bottle"].columns) == canon
    leaves = _leaves(5)
    assert vd.merkle_root(leaves) == da.merkle_root(leaves)


def test_script_end_to_end(client, monkeypatch, capsys):
    vd = _load_script()

    def get_json(url):
        path = url.split("http://api.test", 1)[1]
        r = client.get(path)
        if r.status_code >= 400:
            raise vd.urllib.error.HTTPError(url, r.status_code, "err", {}, None)
        return r.json()

    latest = client.get("/api/v1/attestations/runs/latest").json()
    memo = da.build_memo(latest["run_id"], latest["run_root"], latest["fetched_at"],
                         latest["attestation_count"], latest["row_count"])
    monkeypatch.setattr(vd, "get_json", get_json)
    assert vd.main(["--api", "http://api.test", "--current"]) == 0
    out = capsys.readouterr().out
    assert "PASS" in out and "not on chain" in out

    # Pretend the run is on chain: the memo must carry the run root.
    on_chain = dict(latest, tx_signature="5" * 88, status=da.STATUS_ON_CHAIN)

    def get_json_chain(url):
        return on_chain if url.endswith("/runs/latest") else get_json(url)

    tx = {"transaction": {"message": {"instructions": [{"program": "spl-memo", "parsed": memo}]}}}
    monkeypatch.setattr(vd, "get_json", get_json_chain)
    monkeypatch.setattr(vd, "rpc", lambda url, method, params: tx)
    assert vd.main(["--api", "http://api.test", "--skip-rows"]) == 0
    bad_tx = {"transaction": {"message": {"instructions": [{"program": "spl-memo", "parsed": memo.replace(latest["run_root"], "0" * 64)}]}}}
    monkeypatch.setattr(vd, "rpc", lambda url, method, params: bad_tx)
    assert vd.main(["--api", "http://api.test", "--skip-rows"]) == 1
