"""Data fingerprints: public, read-only proof that stored readings were not edited.

GET  /api/v1/attestations                 attestations, newest first (?source, ?region, ?run_id, ?limit)
GET  /api/v1/attestations/runs            recent ingestion runs with run roots and devnet links
GET  /api/v1/attestations/runs/latest     the newest run, with its roots
GET  /api/v1/attestations/runs/{run_id}   one run, with its roots
GET  /api/v1/attestations/proof           leaf, proof path and root for a stored reading
POST /api/v1/attestations/verify          check a submitted row and proof (computes only, writes nothing)
GET  /api/v1/attestations/{id}            one attestation (root, row count, fetch URLs)
GET  /api/v1/attestations/{id}/rows       the canonical rows behind its root

The hashing rules are in services/data_attestation.py and docs/verification.rst.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from services import data_attestation as da

router = APIRouter()

_ID = r"^[A-Za-z0-9_.:\-]{1,160}$"
_DATE = r"^\d{4}-\d{2}-\d{2}$"


def _run_with_roots(db: Session, run: dict) -> dict:
    attestations = da.run_attestations(db, run["run_id"])
    recomputed = da.run_root_from(attestations).hex() if attestations else None
    return {**run, "run_root_recomputed_matches": recomputed == run["run_root"], "attestations": attestations}


@router.get("", summary="List data attestations (one Merkle root per source and region per run)")
@router.get("/", include_in_schema=False)
def list_attestations(
    source: Optional[str] = Query(default=None, pattern=_ID),
    region: Optional[str] = Query(default=None, pattern=_ID),
    run_id: Optional[str] = Query(default=None, pattern=_ID),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    conds, params = [], {"limit": limit, "offset": offset}
    for col, value in (("a.source", source), ("a.region_id", region), ("a.run_id", run_id)):
        if value:
            key = col.split(".")[1]
            conds.append(f"{col} = :{key}")
            params[key] = value
    where = f"WHERE {' AND '.join(conds)}" if conds else ""
    cols = ", ".join("a." + c.strip() for c in da.ATT_COLUMNS.split(","))
    rows = db.execute(
        text(
            f"""
            SELECT {cols} FROM data_attestations a JOIN data_attestation_runs r ON r.run_id = a.run_id
            {where} ORDER BY r.created_at DESC, a.source, a.region_id LIMIT :limit OFFSET :offset
            """
        ),
        params,
    ).fetchall()
    total = db.execute(
        text(f"SELECT COUNT(*) FROM data_attestations a {where}"), {k: v for k, v in params.items() if k not in ("limit", "offset")}
    ).scalar()
    return {"total": int(total or 0), "limit": limit, "offset": offset, "items": [da.attestation_dict(r) for r in rows]}


@router.get("/runs", summary="Recent ingestion runs: run root, row counts and devnet memo link")
def list_runs(limit: int = Query(default=20, ge=1, le=200), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(
        text(f"SELECT {da.RUN_COLUMNS} FROM data_attestation_runs ORDER BY created_at DESC, run_id DESC LIMIT :n"),
        {"n": limit},
    ).fetchall()
    return {"items": [da.run_dict(r) for r in rows]}


@router.get("/runs/latest", summary="The newest run, with its roots")
def latest_run(db: Session = Depends(get_db)) -> dict:
    run = da.get_run(db)
    if run is None:
        raise HTTPException(status_code=404, detail="No ingestion run has been attested yet")
    return _run_with_roots(db, run)


@router.get("/runs/{run_id}", summary="One run, with its roots and devnet link")
def get_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    run = da.get_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return _run_with_roots(db, run)


@router.get("/proof", summary="Merkle proof for a stored reading: leaf, path, attestation root and run root")
def get_proof(
    source: str = Query(pattern=_ID),
    region: str = Query(pattern=_ID, description='Region id, or "global" for Mauna Loa CO₂'),
    date: str = Query(pattern=_DATE),
    run_id: Optional[str] = Query(default=None, pattern=_ID, description="Default: the newest run holding the reading"),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return da.build_proof(db, source, region, date, run_id)
    except da.ProofError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class ProofStep(BaseModel):
    side: str = Field(pattern=r"^(left|right)$")
    hash: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


class VerifyRequest(BaseModel):
    source: Optional[str] = Field(default=None, pattern=_ID)
    region_id: Optional[str] = Field(default=None, pattern=_ID)
    date: Optional[str] = Field(default=None, pattern=_DATE)
    values: Optional[dict[str, Optional[float]]] = Field(
        default=None, description="The reading's value columns; canonicalised on the server"
    )
    canonical: Optional[str] = Field(default=None, max_length=4096, description="Or the canonical row text itself")
    proof: list[ProofStep] = Field(default_factory=list, max_length=da.MAX_PROOF_STEPS)
    root: Optional[str] = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    run_proof: Optional[list[ProofStep]] = Field(default=None, max_length=da.MAX_PROOF_STEPS)
    run_id: Optional[str] = Field(default=None, pattern=_ID, description="Only match attestations of this run")


@router.post("/verify", summary="Check a submitted row and proof against the stored roots (no writes)")
def verify(body: VerifyRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.values is not None and len(body.values) > 32:
        raise HTTPException(status_code=422, detail="Too many value columns")
    payload = body.model_dump()
    payload["proof"] = [s.model_dump() for s in body.proof]
    if body.run_proof is not None:
        payload["run_proof"] = [s.model_dump() for s in body.run_proof]
    try:
        return da.verify_submission(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{attestation_id}", summary="One attestation: root, row count, dates and fetch URLs")
def get_attestation(attestation_id: str, db: Session = Depends(get_db)) -> dict:
    row = db.execute(
        text(f"SELECT {da.ATT_COLUMNS} FROM data_attestations WHERE id = :i"), {"i": attestation_id}
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Attestation not found")
    return da.attestation_dict(row)


@router.get("/{attestation_id}/rows", summary="The canonical rows behind an attestation's root, in leaf order")
def get_attestation_rows(
    attestation_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=5000, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> dict:
    att = get_attestation(attestation_id, db)
    rows = db.execute(
        text(
            "SELECT idx, date, canonical FROM data_attestation_leaves WHERE attestation_id = :a "
            "ORDER BY idx LIMIT :n OFFSET :o"
        ),
        {"a": attestation_id, "n": limit, "o": offset},
    ).fetchall()
    if not rows and att["row_count"] and offset == 0:
        raise HTTPException(status_code=410, detail="The stored rows of this run were pruned; its root is still listed")
    return {
        "attestation": att, "offset": offset, "limit": limit,
        "rows": [{"index": r.idx, "date": str(r.date), "canonical": r.canonical,
                  "leaf": da.leaf_hash(r.canonical).hex()} for r in rows],
    }
