"""Solana devnet transparency records.

Each contribution or disbursement is written as an SPL Memo whose data is a
compact JSON record (app tag, round id, amount, contribution id, tranche).

Behaviour:
- No network at import time. The RPC client is created lazily on first use.
- The signer comes from the SOLANA_KEYPAIR env var (JSON array of 64 ints or a
  base58 secret key). Without it an ephemeral in-memory keypair is generated and
  nothing is ever written to disk.
- On-chain writes are attempted only when solana/solders are installed AND the
  signer can pay fees: SOLANA_KEYPAIR is set, or SOLANA_AUTO_AIRDROP=1 (devnet
  airdrop thread, started from the app lifespan). Otherwise records are stored
  locally with a hash prefixed "mock_" and status "mock_not_on_chain".
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings

try:  # optional dependency
    from solana.rpc.async_api import AsyncClient
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.message import MessageV0
    from solders.pubkey import Pubkey
    from solders.transaction import VersionedTransaction

    MEMO_PROGRAM_ID: Any = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
    SOLANA_SDK_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without the SDK
    AsyncClient = None  # type: ignore[assignment]
    Keypair = None  # type: ignore[assignment]
    MEMO_PROGRAM_ID = None
    SOLANA_SDK_AVAILABLE = False

logger = logging.getLogger(__name__)

MEMO_PROGRAM_ADDRESS = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
APP_TAG = "threshold"
STATUS_ON_CHAIN = "submitted_on_chain"
STATUS_MOCK = "mock_not_on_chain"
STATUS_FAILED = "mock_rpc_failed"


def parse_keypair(raw: str) -> Optional["Keypair"]:
    """Parse a JSON byte array or a base58 secret key. Returns None when unusable."""
    if not raw or Keypair is None:
        return None
    raw = raw.strip()
    try:
        if raw.startswith("["):
            return Keypair.from_bytes(bytes(json.loads(raw)))
        return Keypair.from_base58_string(raw)
    except Exception as exc:
        logger.error("SOLANA_KEYPAIR is set but could not be parsed (%s); using an ephemeral keypair", type(exc).__name__)
        return None


def build_memo(
    *,
    kind: str,
    round_id: str,
    amount_usd: float,
    contribution_id: Optional[str] = None,
    tranche: int = 0,
) -> str:
    """Structured, compact JSON memo (well under the ~566 byte memo limit)."""
    record: dict[str, Any] = {
        "app": APP_TAG,
        "v": 1,
        "kind": kind,
        "round_id": round_id,
        "amount_usd": round(float(amount_usd), 2),
        "tranche": int(tranche),
    }
    if contribution_id:
        record["contribution_id"] = contribution_id
    return json.dumps(record, separators=(",", ":"), sort_keys=True)


def _run_sync(factory):
    """Run an async RPC call from sync code (FastAPI runs sync routes in a worker thread)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(factory())).result()


def rpc_is_devnet_or_local(url: Optional[str]) -> bool:
    """Only devnet or a local validator may receive writes; never mainnet (real SOL)."""
    u = (url or "https://api.devnet.solana.com").lower()
    return "devnet" in u or "localhost" in u or "127.0.0.1" in u


def explorer_url(tx_hash: Optional[str], on_chain: bool) -> Optional[str]:
    if not tx_hash or not on_chain:
        return None
    cluster = "devnet" if "devnet" in (settings.solana_rpc_url or "devnet") else "mainnet-beta"
    return f"https://explorer.solana.com/tx/{tx_hash}?cluster={cluster}"


class SolanaService:
    def __init__(self) -> None:
        self._airdrop_started = False
        self.keypair = None
        self.signer_source = "none"
        if not SOLANA_SDK_AVAILABLE:
            return
        env_keypair = parse_keypair(settings.solana_keypair)
        if env_keypair is not None:
            self.keypair = env_keypair
            self.signer_source = "env"
        else:
            self.keypair = Keypair()
            self.signer_source = "ephemeral"

    # ------------------------------------------------------------------ state
    @property
    def sdk_available(self) -> bool:
        return SOLANA_SDK_AVAILABLE

    @property
    def is_ready(self) -> bool:
        """True when an on-chain memo write will be attempted."""
        if not SOLANA_SDK_AVAILABLE or self.keypair is None:
            return False
        if not rpc_is_devnet_or_local(settings.solana_rpc_url):
            logger.error("SOLANA_RPC_URL is not devnet/localnet; on-chain writes are disabled (devnet only).")
            return False
        return self.signer_source == "env" or bool(settings.solana_auto_airdrop)

    @property
    def pubkey(self) -> Optional[str]:
        return str(self.keypair.pubkey()) if self.keypair is not None else None

    def _new_client(self):
        """A fresh client per call: the RPC client is bound to the event loop that uses it."""
        return AsyncClient(settings.solana_rpc_url or "https://api.devnet.solana.com", timeout=10)

    def _rpc(self, call):
        """call(client) -> awaitable. Runs it on a short-lived client and closes it."""

        async def runner():
            async with self._new_client() as client:
                return await call(client)

        return _run_sync(runner)

    # ---------------------------------------------------------------- airdrop
    def maybe_start_airdrop(self) -> bool:
        """Start the devnet airdrop thread only when SOLANA_AUTO_AIRDROP=1."""
        if self._airdrop_started or not settings.solana_auto_airdrop or not SOLANA_SDK_AVAILABLE or self.keypair is None:
            return False
        self._airdrop_started = True
        threading.Thread(target=self._request_airdrop, daemon=True, name="solana-airdrop").start()
        return True

    def _request_airdrop(self) -> None:
        import time

        for attempt in range(5):
            try:
                balance = self._rpc(lambda c: c.get_balance(self.keypair.pubkey())).value
                if balance >= 100_000_000:  # 0.1 SOL is plenty for memo fees
                    logger.info("Solana signer funded: %.3f SOL", balance / 1e9)
                    return
                self._rpc(lambda c: c.request_airdrop(self.keypair.pubkey(), 1_000_000_000))
                logger.info("Requested devnet airdrop (attempt %d)", attempt + 1)
                time.sleep(12)
            except Exception as exc:
                logger.warning("Airdrop attempt %d failed: %s", attempt + 1, exc)
                time.sleep(8 * (attempt + 1))
        logger.warning("Airdrops exhausted. Fund manually: solana airdrop 1 %s --url devnet", self.pubkey)

    # ----------------------------------------------------------------- writes
    def _send_memo(self, memo: str) -> str:
        ix = Instruction(
            program_id=MEMO_PROGRAM_ID,
            accounts=[AccountMeta(pubkey=self.keypair.pubkey(), is_signer=True, is_writable=True)],
            data=memo.encode("utf-8"),
        )

        async def send(client):
            blockhash = (await client.get_latest_blockhash()).value.blockhash
            msg = MessageV0.try_compile(
                payer=self.keypair.pubkey(),
                instructions=[ix],
                address_lookup_table_accounts=[],
                recent_blockhash=blockhash,
            )
            tx = VersionedTransaction(msg, [self.keypair])
            return (await client.send_transaction(tx)).value

        return str(self._rpc(send))

    def record(
        self,
        db: Session,
        *,
        round_id: str,
        amount_usdc: float,
        tranche: int,
        kind: str,
        contribution_id: Optional[str] = None,
        to_wallet: str = "verified-charity-wallet",
    ) -> dict:
        memo = build_memo(
            kind=kind,
            round_id=round_id,
            amount_usd=amount_usdc,
            contribution_id=contribution_id,
            tranche=tranche,
        )
        tx_hash = f"mock_{uuid.uuid4().hex}"
        status = STATUS_MOCK
        on_chain = False

        if self.is_ready:
            try:
                tx_hash = self._send_memo(memo)
                status = STATUS_ON_CHAIN
                on_chain = True
                logger.info("Solana memo submitted: %s", tx_hash)
            except Exception as exc:
                logger.warning("Solana memo failed, storing a mock record instead: %s", exc)
                status = STATUS_FAILED

        db.execute(
            text(
                """
                INSERT INTO solana_transactions (
                    tx_hash, from_wallet, to_wallet, amount_usdc, memo,
                    round_id, tranche, timestamp, status
                ) VALUES (
                    :tx_hash, :from_wallet, :to_wallet, :amount_usdc, :memo,
                    :round_id, :tranche, :timestamp, :status
                )
                """
            ),
            {
                "tx_hash": tx_hash,
                "from_wallet": self.pubkey or "threshold-demo-signer",
                "to_wallet": to_wallet,
                "amount_usdc": amount_usdc,
                "memo": memo,
                "round_id": round_id,
                "tranche": tranche,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": status,
            },
        )
        return {
            "tx_hash": tx_hash,
            "status": status,
            "on_chain": on_chain,
            "memo": memo,
            "explorer_url": explorer_url(tx_hash, on_chain),
        }

    def balance_sol(self) -> Optional[float]:
        if not self.is_ready:
            return None
        try:
            return round(self._rpc(lambda c: c.get_balance(self.keypair.pubkey())).value / 1e9, 4)
        except Exception:
            return None


solana_service = SolanaService()
