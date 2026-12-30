"""Solana Pay donations in devnet USDC.

A donation request is a Solana Pay *transfer request* URL
(https://docs.solanapay.com/spec):

    solana:<recipient>?amount=<decimal>&spl-token=<mint>&reference=<pubkey>
        &label=<label>&message=<message>&memo=<memo>

The donor's wallet builds and signs the transfer itself and adds the unique
``reference`` pubkey to the transfer instruction as a read-only key. The server
never holds the donor's funds or keys. To confirm a payment it:

1. lists the confirmed signatures that touch the reference
   (``getSignaturesForAddress``), then
2. loads each transaction (``getTransaction`` with ``jsonParsed``) and checks
   that it succeeded, that it contains the reference, and that the recipient's
   token balance for the expected mint grew by exactly the requested amount.

Everything except :func:`fetch_signatures` and :func:`fetch_transaction` is a
pure function over plain dicts shaped like the RPC's JSON, so it is unit-tested
without a network. The RPC helpers go through ``solana_service._rpc`` (a fresh
async client per call), which the test suite replaces.

Devnet only: callers check ``rpc_is_devnet_or_local`` before creating a request.
1 devnet USDC is counted as 1 USD in the round's raised amount.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional, Sequence
from urllib.parse import quote

USDC_DECIMALS = 6
# How long a pending donation request stays valid.
REQUEST_TTL_MINUTES = 30
# getSignaturesForAddress page size; a fresh reference normally has one signature.
SIGNATURE_LIMIT = 20
ACCEPTED_CONFIRMATIONS = ("confirmed", "finalized")

STATUS_PENDING = "pending"
STATUS_PAID = "paid"
STATUS_EXPIRED = "expired"


class TransferInvalid(Exception):
    """The transaction is not a valid payment for this request."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class ValidTransfer:
    signature: str
    payer: Optional[str]
    amount_base_units: int
    slot: Optional[int]
    block_time: Optional[int]


# ─────────────────────────────────────────────────────────────── amounts ──
def _decimal(amount: Any) -> Decimal:
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"not a number: {amount!r}") from exc
    if not value.is_finite():
        raise ValueError(f"not a finite number: {amount!r}")
    return value


def to_base_units(amount: Any, decimals: int = USDC_DECIMALS) -> int:
    """Token amount -> integer base units (USDC has 6 decimals). Rejects extra precision."""
    value = _decimal(amount)
    scaled = value.scaleb(decimals)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount!r} has more than {decimals} decimal places")
    return int(scaled)


def format_amount(amount: Any, decimals: int = USDC_DECIMALS) -> str:
    """Spec-compliant amount: plain decimal, no exponent, no trailing zeros, leading 0 below 1.

    format_amount(25) == "25", format_amount(0.5) == "0.5", format_amount("1.250") == "1.25"
    """
    value = _decimal(amount).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    if value < 0:
        raise ValueError("amount must not be negative")
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# ──────────────────────────────────────────────────────────────────── URL ──
def _encode(value: str) -> str:
    """Percent-encode like JavaScript's encodeURIComponent (UTF-8)."""
    return quote(value, safe="-_.!~*'()")


def build_transfer_url(
    recipient: str,
    *,
    amount: Any = None,
    spl_token: Optional[str] = None,
    references: Sequence[str] = (),
    label: Optional[str] = None,
    message: Optional[str] = None,
    memo: Optional[str] = None,
) -> str:
    """Build a Solana Pay transfer request URL.

    Parameter order follows the spec's examples: amount, spl-token, reference(s),
    label, message, memo. Pubkeys are base58 and go in unencoded (the spec puts
    the recipient in the URL path as-is); label, message and memo are
    URL-encoded.
    """
    if not recipient:
        raise ValueError("recipient is required")
    params: list[tuple[str, str]] = []
    if amount is not None:
        params.append(("amount", format_amount(amount)))
    if spl_token:
        params.append(("spl-token", spl_token))
    for ref in references:
        params.append(("reference", ref))
    if label:
        params.append(("label", _encode(label)))
    if message:
        params.append(("message", _encode(message)))
    if memo:
        params.append(("memo", _encode(memo)))
    query = "&".join(f"{key}={value}" for key, value in params)
    return f"solana:{recipient}" + (f"?{query}" if query else "")


# ───────────────────────────────────────────────────────────── validation ──
def pick_signatures(results: Iterable[dict]) -> list[str]:
    """Signatures from getSignaturesForAddress that succeeded and are at least confirmed.

    Returned oldest first, so the first payment for a reference wins.
    """
    picked = []
    for item in results or []:
        if not isinstance(item, dict) or item.get("err") is not None:
            continue
        status = str(item.get("confirmationStatus") or "").lower()
        if status in ACCEPTED_CONFIRMATIONS and item.get("signature"):
            picked.append(str(item["signature"]))
    return list(reversed(picked))  # the RPC lists newest first


def _account_keys(tx: dict) -> list[dict]:
    """accountKeys as [{pubkey, signer, writable}], for jsonParsed or plain json encodings."""
    message = ((tx.get("transaction") or {}).get("message")) or {}
    keys = []
    for index, key in enumerate(message.get("accountKeys") or []):
        if isinstance(key, dict):
            keys.append({"pubkey": str(key.get("pubkey")), "signer": bool(key.get("signer"))})
        else:  # "json" encoding: plain strings; signers come first
            header = message.get("header") or {}
            keys.append({"pubkey": str(key), "signer": index < int(header.get("numRequiredSignatures", 1))})
    return keys


def _token_amounts(balances: Iterable[dict], *, owner: str) -> dict[int, tuple[str, int]]:
    """accountIndex -> (mint, base-unit amount) for token accounts owned by owner."""
    out: dict[int, tuple[str, int]] = {}
    for bal in balances or []:
        if not isinstance(bal, dict) or bal.get("owner") != owner:
            continue
        try:
            amount = int((bal.get("uiTokenAmount") or {}).get("amount"))
            out[int(bal["accountIndex"])] = (str(bal.get("mint")), amount)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def token_deltas(meta: dict, owner: str) -> dict[str, int]:
    """Net change per mint of all token accounts owned by owner in this transaction."""
    pre = _token_amounts(meta.get("preTokenBalances"), owner=owner)
    post = _token_amounts(meta.get("postTokenBalances"), owner=owner)
    deltas: dict[str, int] = {}
    for index in set(pre) | set(post):
        mint = (post.get(index) or pre.get(index))[0]
        after = post[index][1] if index in post else 0
        before = pre[index][1] if index in pre else 0
        deltas[mint] = deltas.get(mint, 0) + after - before
    return deltas


def validate_transfer(
    tx: Optional[dict],
    *,
    recipient: str,
    mint: str,
    amount_base_units: int,
    reference: str,
) -> ValidTransfer:
    """Check a getTransaction (jsonParsed) result against a donation request.

    Raises TransferInvalid with a short reason code:
    not_found, transaction_failed, reference_missing, wrong_mint,
    recipient_not_credited, amount_mismatch.
    """
    if not tx or not isinstance(tx, dict):
        raise TransferInvalid("not_found", "transaction not found at confirmed commitment")
    meta = tx.get("meta")
    if not isinstance(meta, dict):
        raise TransferInvalid("not_found", "transaction has no status metadata")
    if meta.get("err") is not None:
        raise TransferInvalid("transaction_failed", json.dumps(meta.get("err"), default=str))

    keys = _account_keys(tx)
    if reference not in {k["pubkey"] for k in keys}:
        raise TransferInvalid("reference_missing", "the reference key is not in this transaction")

    deltas = token_deltas(meta, recipient)
    received = deltas.get(mint, 0)
    if received == 0:
        other = sorted(m for m, d in deltas.items() if d > 0)
        if other:
            raise TransferInvalid("wrong_mint", f"recipient received {', '.join(other)}, expected {mint}")
        raise TransferInvalid("recipient_not_credited", "no balance change for the recipient's token account")
    if received != int(amount_base_units):
        raise TransferInvalid(
            "amount_mismatch", f"recipient received {received} base units, expected {int(amount_base_units)}"
        )

    signatures = (tx.get("transaction") or {}).get("signatures") or []
    payer = next((k["pubkey"] for k in keys if k["signer"]), None)
    return ValidTransfer(
        signature=str(signatures[0]) if signatures else "",
        payer=payer,
        amount_base_units=received,
        slot=tx.get("slot"),
        block_time=tx.get("blockTime"),
    )


def find_valid_transfer(
    signature_results: Iterable[dict],
    load_transaction,
    *,
    recipient: str,
    mint: str,
    amount_base_units: int,
    reference: str,
) -> tuple[Optional[ValidTransfer], list[str]]:
    """First valid payment among the reference's signatures, and the reasons others failed.

    load_transaction(signature) -> getTransaction result dict or None.
    """
    rejected: list[str] = []
    for signature in pick_signatures(signature_results):
        try:
            valid = validate_transfer(
                load_transaction(signature),
                recipient=recipient,
                mint=mint,
                amount_base_units=amount_base_units,
                reference=reference,
            )
        except TransferInvalid as exc:
            rejected.append(exc.reason)
            continue
        if not valid.signature:
            valid = ValidTransfer(signature, valid.payer, valid.amount_base_units, valid.slot, valid.block_time)
        return valid, rejected
    return None, rejected


# ──────────────────────────────────────────────────────────────────── RPC ──
def fetch_signatures(reference: str) -> list[dict]:
    """getSignaturesForAddress(reference) at confirmed commitment, as RPC-shaped dicts."""
    from solana.rpc.commitment import Confirmed
    from solders.pubkey import Pubkey

    from services.solana_service import solana_service

    address = Pubkey.from_string(reference)

    async def call(client):
        resp = await client.get_signatures_for_address(address, limit=SIGNATURE_LIMIT, commitment=Confirmed)
        return json.loads(resp.to_json()).get("result") or []

    return solana_service._rpc(call)


def fetch_transaction(signature: str) -> Optional[dict]:
    """getTransaction(signature, jsonParsed) at confirmed commitment, as an RPC-shaped dict."""
    from solana.rpc.commitment import Confirmed
    from solders.signature import Signature

    from services.solana_service import solana_service

    sig = Signature.from_string(signature)

    async def call(client):
        resp = await client.get_transaction(
            sig, encoding="jsonParsed", commitment=Confirmed, max_supported_transaction_version=0
        )
        return json.loads(resp.to_json()).get("result")

    return solana_service._rpc(call)
