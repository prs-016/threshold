"""Donor voting on priorities, signed with Solana wallets (devnet donors).

Mounted under /api/v1:

GET  /votes/nonce                 -> single-use nonce (5 min) for one signed vote
GET  /proposals                   -> all proposals with their weighted tallies
GET  /proposals/{id}              -> one proposal with its tally
GET  /proposals/{id}/results      -> tally plus every vote (wallet, weight, signature)
POST /proposals                   -> create (X-Admin-Token)
POST /proposals/{id}/close        -> close now (X-Admin-Token)
POST /proposals/{id}/vote         -> cast or replace a wallet-signed vote

See services/voting.py for the signed message and how weights are computed.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from rate_limit import SlidingWindowLimiter, client_ip
from security import require_admin
from services import voting as svc

logger = logging.getLogger(__name__)
router = APIRouter()

# VOTING_NONCE_RATE_LIMIT: nonce requests per client IP per minute (0 disables).
nonce_limiter = SlidingWindowLimiter(limit=lambda: settings.voting_nonce_rate_limit, window_seconds=60.0)


def limit_nonces(request: Request) -> None:
    retry_after = nonce_limiter.check(client_ip(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many vote nonces requested from this address. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )


# ─────────────────────────────────────────────────────────────── models ──
class NonceResponse(BaseModel):
    nonce: str
    issued: str = Field(description="Server time to put on the signed message's issued: line")
    expires_at: str
    message_format: str


class ProposalCreate(BaseModel):
    question: str = Field(..., min_length=5, max_length=300)
    description: Optional[str] = Field(default=None, max_length=2000)
    options: list[str] = Field(..., min_length=svc.MIN_OPTIONS, max_length=svc.MAX_OPTIONS)
    opens_at: Optional[str] = Field(default=None, description="ISO 8601; default now")
    closes_at: str = Field(..., description="ISO 8601, after opens_at and in the future")

    @field_validator("question")
    @classmethod
    def _question(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 5:
            raise ValueError("question is too short")
        return value

    @field_validator("options")
    @classmethod
    def _options(cls, value: list[str]) -> list[str]:
        cleaned = [" ".join(str(v).split()) for v in value]
        if any(not v or len(v) > 120 for v in cleaned):
            raise ValueError("each option must be 1-120 characters")
        if len({v.lower() for v in cleaned}) != len(cleaned):
            raise ValueError("options must be different")
        return cleaned


class VoteRequest(BaseModel):
    wallet: str = Field(..., min_length=32, max_length=44)
    option_id: str = Field(..., min_length=1, max_length=64)
    nonce: str = Field(..., min_length=8, max_length=64)
    issued: str = Field(..., min_length=10, max_length=40)
    signature: str = Field(..., min_length=64, max_length=100, description="base58 ed25519 signature")


class OptionResult(BaseModel):
    id: str
    label: str
    weighted_total: float
    weighted_votes: int
    zero_weight_votes: int
    share: Optional[float]


class VoteRecord(BaseModel):
    wallet: str
    option_id: str
    weight: float
    signature: str
    message: str
    voted_at: str


class ProposalOut(BaseModel):
    id: str
    question: str
    description: Optional[str]
    opens_at: str
    closes_at: str
    created_at: str
    status: str
    options: list[OptionResult]
    total_weight: float
    total_votes: int
    zero_weight_votes: int
    require_donation: bool
    weight_rule: str


class ProposalResults(ProposalOut):
    votes: list[VoteRecord]


class VoteAccepted(BaseModel):
    proposal_id: str
    wallet: str
    option_id: str
    weight: float
    replaced: bool
    message: str


WEIGHT_RULE = (
    "Weight = total USD of the wallet's paid Solana Pay donations (devnet USDC, confirmed on chain), "
    "counting donations paid before the proposal closes. Wallets with no donation count with weight 0."
)


# ────────────────────────────────────────────────────────────── helpers ──
def _proposal_or_404(db: Session, proposal_id: str):
    row = db.execute(
        text("SELECT id, question, description, opens_at, closes_at, created_at FROM proposals WHERE id = :id"),
        {"id": proposal_id},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return row


def _options(db: Session, proposal_id: str) -> list[tuple[str, str]]:
    rows = db.execute(
        text("SELECT id, label FROM proposal_options WHERE proposal_id = :id ORDER BY position"),
        {"id": proposal_id},
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def _votes(db: Session, proposal_id: str):
    return db.execute(
        text(
            "SELECT wallet, option_id, signature, message, updated_at FROM votes "
            "WHERE proposal_id = :id ORDER BY updated_at, wallet"
        ),
        {"id": proposal_id},
    ).fetchall()


def _build(db: Session, row, *, with_votes: bool):
    options = _options(db, row.id)
    votes = _votes(db, row.id)
    status = svc.proposal_status(row.opens_at, row.closes_at)
    # A closed proposal counts donations up to its close; an open one counts all paid so far.
    cutoff = row.closes_at if status == svc.STATUS_CLOSED else None
    weights = svc.donation_weights(db, (v.wallet for v in votes), cutoff=cutoff)
    tallies = svc.tally(options, [(v.option_id, weights.get(v.wallet, 0.0)) for v in votes])
    payload = dict(
        id=row.id,
        question=row.question,
        description=row.description,
        opens_at=row.opens_at,
        closes_at=row.closes_at,
        created_at=row.created_at,
        status=status,
        options=[
            OptionResult(
                id=t.option_id,
                label=t.label,
                weighted_total=t.weighted_total,
                weighted_votes=t.weighted_votes,
                zero_weight_votes=t.zero_weight_votes,
                share=t.share,
            )
            for t in tallies
        ],
        total_weight=round(sum(t.weighted_total for t in tallies), 2),
        total_votes=len(votes),
        zero_weight_votes=sum(t.zero_weight_votes for t in tallies),
        require_donation=bool(settings.voting_require_donation),
        weight_rule=WEIGHT_RULE,
    )
    if not with_votes:
        return ProposalOut(**payload)
    records = [
        VoteRecord(
            wallet=v.wallet,
            option_id=v.option_id,
            weight=weights.get(v.wallet, 0.0),
            signature=v.signature,
            message=v.message,
            voted_at=v.updated_at,
        )
        for v in votes
    ]
    return ProposalResults(**payload, votes=records)


def _consume_nonce(db: Session, nonce: str, now_iso: str) -> None:
    row = db.execute(
        text("SELECT expires_at, used_at FROM vote_nonces WHERE nonce = :n"), {"n": nonce}
    ).fetchone()
    if row is None:
        raise svc.VoteRejected(400, "unknown nonce; request a new one")
    if row.used_at is not None:
        raise svc.VoteRejected(409, "nonce already used; request a new one")
    expires = svc.parse_utc(row.expires_at)
    if expires is None or svc.parse_utc(now_iso) >= expires:
        raise svc.VoteRejected(410, "nonce expired; request a new one")
    claimed = db.execute(
        text("UPDATE vote_nonces SET used_at = :now WHERE nonce = :n AND used_at IS NULL"),
        {"now": now_iso, "n": nonce},
    ).rowcount
    if claimed != 1:
        raise svc.VoteRejected(409, "nonce already used; request a new one")


# ──────────────────────────────────────────────────────────── endpoints ──
@router.get(
    "/votes/nonce",
    response_model=NonceResponse,
    summary="A single-use nonce for one wallet-signed vote (valid 5 minutes)",
    responses={429: {"description": "Rate limited (VOTING_NONCE_RATE_LIMIT per IP per minute)"}},
    dependencies=[Depends(limit_nonces)],
)
def get_vote_nonce(db: Session = Depends(get_db)) -> NonceResponse:
    now = svc.now_utc()
    issued = svc.iso(now)
    expires = svc.iso(now + timedelta(seconds=svc.NONCE_TTL_SECONDS))
    nonce = svc.new_nonce()
    # Expired nonces are useless (the vote check rejects them), so drop them here.
    db.execute(text("DELETE FROM vote_nonces WHERE expires_at < :now"), {"now": issued})
    db.execute(
        text("INSERT INTO vote_nonces (nonce, issued_at, expires_at, used_at) VALUES (:n, :i, :e, NULL)"),
        {"n": nonce, "i": issued, "e": expires},
    )
    db.commit()
    return NonceResponse(
        nonce=nonce,
        issued=issued,
        expires_at=expires,
        message_format=svc.build_vote_message("<proposal id>", "<option id>", "<nonce>", "<issued>"),
    )


@router.get("/proposals", response_model=list[ProposalOut], summary="All proposals, newest first, with tallies")
def list_proposals(db: Session = Depends(get_db)) -> list[ProposalOut]:
    rows = db.execute(
        text(
            "SELECT id, question, description, opens_at, closes_at, created_at FROM proposals "
            "ORDER BY created_at DESC, id"
        )
    ).fetchall()
    return [_build(db, row, with_votes=False) for row in rows]


@router.get("/proposals/{proposal_id}", response_model=ProposalOut, responses={404: {"description": "Unknown proposal"}})
def get_proposal(proposal_id: str, db: Session = Depends(get_db)) -> ProposalOut:
    return _build(db, _proposal_or_404(db, proposal_id), with_votes=False)


@router.get(
    "/proposals/{proposal_id}/results",
    response_model=ProposalResults,
    summary="Weighted tally plus every vote: wallet, weight, and its signature for anyone to re-check",
    responses={404: {"description": "Unknown proposal"}},
)
def get_results(proposal_id: str, db: Session = Depends(get_db)) -> ProposalResults:
    return _build(db, _proposal_or_404(db, proposal_id), with_votes=True)


@router.post(
    "/proposals",
    response_model=ProposalOut,
    status_code=201,
    summary="Create a proposal (admin)",
    dependencies=[Depends(require_admin)],
    responses={403: {"description": "Missing or wrong X-Admin-Token"}, 422: {"description": "Bad times or options"}},
)
def create_proposal(payload: ProposalCreate, db: Session = Depends(get_db)) -> ProposalOut:
    now = svc.now_utc()
    opens = svc.parse_utc(payload.opens_at) if payload.opens_at else now
    closes = svc.parse_utc(payload.closes_at)
    if opens is None:
        raise HTTPException(status_code=422, detail="opens_at is not an ISO 8601 time")
    if closes is None:
        raise HTTPException(status_code=422, detail="closes_at is not an ISO 8601 time")
    if closes <= opens:
        raise HTTPException(status_code=422, detail="closes_at must be after opens_at")
    if closes <= now:
        raise HTTPException(status_code=422, detail="closes_at must be in the future")
    proposal_id = f"prop_{uuid.uuid4().hex[:12]}"
    description = (payload.description or "").strip() or None
    db.execute(
        text(
            "INSERT INTO proposals (id, question, description, opens_at, closes_at, created_at) "
            "VALUES (:id, :q, :d, :o, :c, :t)"
        ),
        {"id": proposal_id, "q": payload.question, "d": description, "o": svc.iso(opens), "c": svc.iso(closes), "t": svc.iso(now)},
    )
    for position, label in enumerate(payload.options):
        db.execute(
            text("INSERT INTO proposal_options (id, proposal_id, label, position) VALUES (:id, :p, :l, :pos)"),
            {"id": f"opt_{uuid.uuid4().hex[:10]}", "p": proposal_id, "l": label, "pos": position},
        )
    db.commit()
    logger.info("Proposal %s created with %d options", proposal_id, len(payload.options))
    return _build(db, _proposal_or_404(db, proposal_id), with_votes=False)


@router.post(
    "/proposals/{proposal_id}/close",
    response_model=ProposalOut,
    summary="Close a proposal now (admin)",
    dependencies=[Depends(require_admin)],
    responses={403: {"description": "Missing or wrong X-Admin-Token"}, 404: {"description": "Unknown proposal"}},
)
def close_proposal(proposal_id: str, db: Session = Depends(get_db)) -> ProposalOut:
    row = _proposal_or_404(db, proposal_id)
    if svc.proposal_status(row.opens_at, row.closes_at) != svc.STATUS_CLOSED:
        now = svc.iso(svc.now_utc())
        opens = row.opens_at if (svc.parse_utc(row.opens_at) or svc.now_utc()) <= svc.now_utc() else now
        db.execute(
            text("UPDATE proposals SET closes_at = :c, opens_at = :o WHERE id = :id"),
            {"c": now, "o": opens, "id": proposal_id},
        )
        db.commit()
    return _build(db, _proposal_or_404(db, proposal_id), with_votes=False)


@router.post(
    "/proposals/{proposal_id}/vote",
    response_model=VoteAccepted,
    summary="Cast or replace a vote signed by a Solana wallet (signMessage; nothing is sent on chain)",
    responses={
        400: {"description": "Unknown nonce"},
        401: {"description": "Signature does not match the wallet and vote"},
        403: {"description": "VOTING_REQUIRE_DONATION=1 and the wallet has no verified donation"},
        404: {"description": "Unknown proposal"},
        409: {"description": "Proposal not open, or nonce already used"},
        410: {"description": "Nonce or signed issued time expired"},
        422: {"description": "Malformed wallet, signature, option or time"},
    },
)
def cast_vote(proposal_id: str, payload: VoteRequest, db: Session = Depends(get_db)) -> VoteAccepted:
    row = _proposal_or_404(db, proposal_id)
    try:
        status = svc.proposal_status(row.opens_at, row.closes_at)
        if status != svc.STATUS_OPEN:
            raise svc.VoteRejected(409, f"Proposal is {status}, not accepting votes")
        if payload.option_id not in {oid for oid, _ in _options(db, proposal_id)}:
            raise svc.VoteRejected(422, "option_id is not an option of this proposal")
        now = svc.now_utc()
        svc.check_issued(payload.issued, now)
        message = svc.build_vote_message(proposal_id, payload.option_id, payload.nonce, payload.issued)
        # Signature first: a bad request must not burn someone's nonce.
        wallet = svc.verify_wallet_signature(payload.wallet, message, payload.signature)
        weight = svc.donation_weights(db, [wallet]).get(wallet, 0.0)
        if settings.voting_require_donation and weight <= 0:
            raise svc.VoteRejected(403, "Only wallets with a verified Solana Pay donation can vote on this server")
        now_iso = svc.iso(now)
        _consume_nonce(db, payload.nonce, now_iso)
        params = {
            "p": proposal_id,
            "w": wallet,
            "o": payload.option_id,
            "s": str(payload.signature).strip(),
            "m": message,
            "n": payload.nonce,
            "now": now_iso,
        }
        replaced = (
            db.execute(
                text(
                    "UPDATE votes SET option_id = :o, signature = :s, message = :m, nonce = :n, updated_at = :now "
                    "WHERE proposal_id = :p AND wallet = :w"
                ),
                params,
            ).rowcount
            == 1
        )
        if not replaced:
            try:
                db.execute(
                    text(
                        "INSERT INTO votes (proposal_id, wallet, option_id, signature, message, nonce, created_at, updated_at) "
                        "VALUES (:p, :w, :o, :s, :m, :n, :now, :now)"
                    ),
                    params,
                )
            except IntegrityError:
                raise svc.VoteRejected(409, "another vote from this wallet arrived at the same time; try again") from None
        db.commit()
    except svc.VoteRejected as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    logger.info("Vote on %s by %s (weight %.2f, replaced=%s)", proposal_id, wallet, weight, replaced)
    return VoteAccepted(
        proposal_id=proposal_id,
        wallet=wallet,
        option_id=payload.option_id,
        weight=weight,
        replaced=replaced,
        message="Vote replaced" if replaced else "Vote recorded",
    )
