from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class SolanaPayRequest(BaseModel):
    amount_usd: float = Field(gt=0, le=100000, examples=[25], description="Amount in devnet USDC (1 USDC is counted as 1 USD)")


class SolanaPayCreated(BaseModel):
    reference: str = Field(description="Unique pubkey the wallet adds to the transfer; poll GET /funding/solana-pay/{reference}")
    url: str = Field(description="Solana Pay transfer request URL (solana:...)")
    round_id: str
    contribution_id: str
    amount_usd: float
    amount: str = Field(description="The URL's amount parameter (USDC, decimal string)")
    recipient: str
    spl_token: str = Field(description="Devnet USDC mint")
    label: str
    message: str
    memo: str
    status: str = Field(description="pending")
    network: str = Field(description='"devnet" or "localnet"; devnet test tokens only')
    created_at: str
    expires_at: str


class SolanaPayStatus(BaseModel):
    reference: str
    round_id: str
    contribution_id: str
    status: str = Field(description="pending, paid or expired")
    amount_usd: float
    recipient: str
    spl_token: str
    expires_at: str
    paid_at: Optional[str] = None
    signature: Optional[str] = Field(default=None, description="The donor's confirmed transfer signature")
    payer: Optional[str] = None
    explorer_url: Optional[str] = None
    record_tx_hash: Optional[str] = Field(default=None, description="THRESHOLD's program/memo record of the contribution")
    record_type: Optional[str] = Field(default=None, description='"program", "memo" or "mock"')
    record_explorer_url: Optional[str] = None
    raised_amount: Optional[float] = None
    check_error: Optional[str] = Field(
        default=None, description="Why the last chain check could not confirm a payment (RPC down, transfer mismatch)"
    )
