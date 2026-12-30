from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from ._types import DateStr


class FundTransaction(BaseModel):
    tx_hash: str
    round_id: str
    tranche: int
    amount_usdc: float
    timestamp: DateStr
    status: str
    from_wallet: str
    to_wallet: str
    memo: str


class DisbursementResponse(BaseModel):
    status: str
    round_id: str
    tranche: int
    amount_usd: float
    solana_tx: str
    blockchain_status: str
    on_chain: bool = False
    explorer_url: Optional[str] = None
    record_type: str = "mock"
    fallback_reason: Optional[str] = None


class TransparencyLedger(BaseModel):
    total_volume_usd: float
    total_transactions: int
    # The THRESHOLD Anchor program id, only when SOLANA_PROGRAM_ID is configured.
    smart_contract_address: Optional[str] = None
    # Where new records go: "program" (Anchor program), "memo" (SPL Memo) or "mock" (local only).
    ledger_mode: str = "mock"
    memo_program: Optional[str] = None
    network: str = "solana-devnet"
    signer: Optional[str] = None
    recent_transactions: list[FundTransaction]


class LedgerRecord(BaseModel):
    tx_hash: str
    kind: str
    record_type: str
    on_chain: bool
    explorer_url: Optional[str] = None
    amount_usd: float
    round_id: str
    tranche: int
    status: str
    timestamp: DateStr
