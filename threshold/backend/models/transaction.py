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


class TransparencyLedger(BaseModel):
    total_volume_usd: float
    total_transactions: int
    smart_contract_address: str
    network: str = "solana-devnet"
    signer: Optional[str] = None
    recent_transactions: list[FundTransaction]
