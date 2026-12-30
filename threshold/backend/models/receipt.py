from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ReceiptVerification(BaseModel):
    verified: Optional[bool] = Field(
        default=None,
        description="true: the on-chain record matches; false: it does not; null: not checked (see reason)",
    )
    reason: str = Field(description='Why, e.g. "not on chain" or what matched or differed')
    network: Optional[str] = Field(default=None, description='"Solana devnet" or "a local Solana validator" when checked')
    cached: bool = Field(default=False, description="The transaction came from the 10-minute cache")


class Receipt(BaseModel):
    receipt_id: str = Field(description="Canonical id for links: the contribution id, else the record's signature")
    contribution_id: Optional[str] = None
    round_id: str
    round_title: Optional[str] = None
    region_id: Optional[str] = None
    region_name: Optional[str] = None
    amount_usd: float
    timestamp: str
    record_type: str = Field(description="program, memo, mock or solana_pay")
    on_chain: bool
    tx_hash: str = Field(description="THRESHOLD's ledger record (a devnet signature when on chain)")
    explorer_url: Optional[str] = None
    payment_tx: Optional[str] = Field(default=None, description="The donor's Solana Pay transfer signature, if paid that way")
    payment_explorer_url: Optional[str] = None
    verification: ReceiptVerification
    matches: list["ReceiptMatch"] = Field(default_factory=list, description="Sponsor matches pledged on this donation")


class ReceiptMatch(BaseModel):
    pool_id: str
    sponsor_name: str
    ratio_label: str = Field(description='e.g. "1:1"')
    matched_usd: float
    status: str = Field(description="pledged (the sponsor has not settled yet) or paid")
    paid_at: Optional[str] = None
    record_type: str = Field(description="memo (on devnet) or mock (not on chain)")
    on_chain: bool
    record_tx_hash: Optional[str] = None
    record_explorer_url: Optional[str] = None


Receipt.model_rebuild()

