#!/usr/bin/env python3
"""Check THRESHOLD's data fingerprints from the outside, with no backend code.

Uses only the Python standard library. It reads the public API and Solana
devnet and redoes every hash itself (rules: docs/verification.rst):

1. every attestation's Merkle root, from its canonical rows (each row is
   parsed and written out again, so a row that is not in canonical form fails);
2. the run root, from the attestation roots and row counts;
3. the run root in the devnet memo of the run's transaction;
4. with --current, that the readings the API serves now (the open-data
   export) still hash to the attested rows.

    python scripts/verify_data.py --api https://your-backend.example.com
    python scripts/verify_data.py --api http://localhost:8000 --run dr_... --current

Exit code 0 when every check that ran passed, 1 otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import ROUND_HALF_EVEN, Context, Decimal

DEFAULT_RPC = "https://api.devnet.solana.com"
USER_AGENT = "threshold-verify/1.0"
QUANTUM = Decimal("0.000001")
WIDE = Context(prec=400)  # the default 28 digits would raise for |value| >= 1e22
# Sources whose readings live in region_features (the open-data export serves those columns).
FEATURE_SOURCES = ("noaa_crw", "open_meteo_marine", "noaa_coastwatch_chl", "calcofi_bottle")


# ---------------------------------------------------------------------------
# The hashing rules, written out again on purpose (no backend imports)
# ---------------------------------------------------------------------------
def format_number(value) -> str:
    if value is None or isinstance(value, bool):
        return "null"
    num = float(value)
    if not math.isfinite(num):
        return "null"
    out = format(Decimal(num).quantize(QUANTUM, rounding=ROUND_HALF_EVEN, context=WIDE), "f")
    if out.startswith("-") and set(out[1:]) <= {"0", "."}:
        out = out[1:]
    return out


def _obj(fields: dict) -> str:
    return "{" + ",".join(f"{json.dumps(k)}:{fields[k]}" for k in sorted(fields)) + "}"


def canonical_row(source: str, region_id: str, day: str, values: dict, columns) -> str:
    fields = {"source": json.dumps(source), "region_id": json.dumps(region_id), "date": json.dumps(day[:10])}
    for col in columns:
        fields[col] = format_number(values.get(col))
    return _obj(fields)


def canonical_summary(source: str, region_id: str, root: str, row_count: int) -> str:
    return _obj({"source": json.dumps(source), "region_id": json.dumps(region_id), "root": json.dumps(root),
                 "row_count": str(int(row_count))})


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def leaf_hash(canonical: str) -> bytes:
    return sha(b"\x00" + canonical.encode("utf-8"))


def node_hash(left: bytes, right: bytes) -> bytes:
    return sha(b"\x01" + left + right)


def run_leaf_hash(summary: str) -> bytes:
    return sha(b"\x02" + summary.encode("utf-8"))


def merkle_root(leaves: list) -> bytes:
    level = list(leaves)
    while len(level) > 1:
        nxt = [node_hash(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0]


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def get_json(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def rpc(url: str, method: str, params: list):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        out = json.loads(resp.read().decode("utf-8"))
    if out.get("error"):
        raise RuntimeError(f"RPC error: {out['error']}")
    return out.get("result")


def memo_texts(tx: dict) -> list:
    """Memo strings in a jsonParsed transaction (outer instructions)."""
    found = []
    for ix in (tx.get("transaction") or {}).get("message", {}).get("instructions", []):
        if ix.get("program") == "spl-memo" or ix.get("programId") == "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr":
            parsed = ix.get("parsed")
            if isinstance(parsed, str):
                found.append(parsed)
    return found


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.failed = 0

    def ok(self, msg: str) -> None:
        print(f"  ok    {msg}")

    def fail(self, msg: str) -> None:
        self.failed += 1
        print(f"  FAIL  {msg}")

    def note(self, msg: str) -> None:
        print(f"  note  {msg}")


def check_rows(api: str, att: dict, rep: Report) -> list:
    url = f"{api}/api/v1/attestations/{urllib.parse.quote(att['id'])}/rows?limit=5000"
    try:
        body = get_json(url)
    except urllib.error.HTTPError as exc:
        if exc.code == 410:
            rep.note(f"{att['id']}: rows pruned on the server, root not recomputed")
            return []
        raise
    rows = body["rows"]
    leaves = []
    for r in rows:
        parsed = json.loads(r["canonical"])
        again = canonical_row(parsed.get("source"), parsed.get("region_id"), parsed.get("date"), parsed, att["columns"])
        if again != r["canonical"] or parsed.get("source") != att["source"] or parsed.get("region_id") != att["region_id"]:
            rep.fail(f"{att['id']}: row {r['index']} is not in canonical form")
        leaves.append(leaf_hash(again))
    if len(rows) != att["row_count"]:
        rep.fail(f"{att['id']}: {len(rows)} rows served, attestation says {att['row_count']}")
    elif leaves and merkle_root(leaves).hex() == att["root"]:
        rep.ok(f"{att['source']}/{att['region_id']}: {len(rows)} rows hash to root {att['root'][:16]}…")
    else:
        rep.fail(f"{att['id']}: rows do not hash to the stored root")
    return [json.loads(r["canonical"]) for r in rows]


def check_current(api: str, att: dict, attested: list, rep: Report) -> None:
    if att["source"] not in FEATURE_SOURCES or not attested:
        return
    query = urllib.parse.urlencode({"from": att["date_from"], "to": att["date_to"]})
    body = get_json(f"{api}/api/v1/export/regions/{urllib.parse.quote(att['region_id'])}.json?{query}")
    served = {row["date"][:10]: row for row in body.get("rows", [])}
    changed = []
    for row in attested:
        now = served.get(row["date"])
        want = canonical_row(att["source"], att["region_id"], row["date"], row, att["columns"])
        got = canonical_row(att["source"], att["region_id"], row["date"], now or {}, att["columns"]) if now else None
        if got != want:
            changed.append(row["date"])
    if changed:
        rep.fail(f"{att['source']}/{att['region_id']}: {len(changed)} served readings differ from the attested ones "
                 f"(first: {changed[0]}); a newer run may have replaced them, check that run too")
    else:
        rep.ok(f"{att['source']}/{att['region_id']}: served readings match the attested rows")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default=os.environ.get("THRESHOLD_API_URL", "http://localhost:8000"),
                        help="Backend base URL (default: $THRESHOLD_API_URL or http://localhost:8000)")
    parser.add_argument("--run", default=None, help="Run id (default: the newest run)")
    parser.add_argument("--rpc", default=DEFAULT_RPC, help="Solana devnet RPC URL")
    parser.add_argument("--skip-chain", action="store_true", help="Do not read the devnet memo")
    parser.add_argument("--skip-rows", action="store_true", help="Do not recompute roots from rows")
    parser.add_argument("--current", action="store_true", help="Also compare with the readings served now")
    args = parser.parse_args(argv)
    api = args.api.rstrip("/")
    rep = Report()

    path = f"/api/v1/attestations/runs/{urllib.parse.quote(args.run)}" if args.run else "/api/v1/attestations/runs/latest"
    run = get_json(api + path)
    print(f"Run {run['run_id']} (fetched {run['fetched_at']}): {run['attestation_count']} attestations, "
          f"{run['row_count']} rows")
    atts = run["attestations"]

    if not args.skip_rows:
        for att in atts:
            attested = check_rows(api, att, rep)
            if args.current:
                check_current(api, att, attested, rep)

    run_root = merkle_root([run_leaf_hash(canonical_summary(a["source"], a["region_id"], a["root"], a["row_count"]))
                            for a in sorted(atts, key=lambda a: (a["source"], a["region_id"]))]).hex()
    if run_root == run["run_root"]:
        rep.ok(f"run root {run_root}")
    else:
        rep.fail(f"run root recomputed as {run_root}, API says {run['run_root']}")
    if sum(a["row_count"] for a in atts) != run["row_count"] or len(atts) != run["attestation_count"]:
        rep.fail("attestation or row counts do not add up to the run's totals")

    if args.skip_chain:
        rep.note("devnet check skipped")
    elif not run.get("tx_signature"):
        rep.note(f"not on chain (status {run['status']}): the run root was not written to devnet")
    else:
        tx = rpc(args.rpc, "getTransaction", [run["tx_signature"], {"encoding": "jsonParsed", "commitment": "confirmed",
                                                                    "maxSupportedTransactionVersion": 0}])
        if tx is None:
            rep.fail(f"transaction {run['tx_signature']} not found on {args.rpc}")
        else:
            memos = []
            for text in memo_texts(tx):
                try:
                    memos.append(json.loads(text))
                except ValueError:
                    continue
            match = [m for m in memos if m.get("kind") == "data_attestation" and m.get("run_id") == run["run_id"]]
            if match and match[0].get("run_root") == run_root:
                rep.ok(f"devnet memo in {run['tx_signature'][:16]}… carries the run root")
            else:
                rep.fail("the devnet memo does not carry this run root")

    print("PASS" if rep.failed == 0 else f"FAIL ({rep.failed} problem(s))")
    return 0 if rep.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
