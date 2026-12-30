"""Solana devnet transparency records.

Two on-chain paths, chosen per record (the response's record_type says which):

- "program": when SOLANA_PROGRAM_ID is a valid pubkey and the signer is ready
  (devnet/local only), contributions call the THRESHOLD Anchor program's
  record_contribution and disbursements call disburse_tranche (with a
  submit_progress_report first when the program needs one). The round must
  have been opened on chain first (POST /api/v1/admin/chain/init-round/{id}).
- "memo": otherwise, or when the round is not initialized on chain or its
  on-chain state does not allow the step, the record is written as an SPL
  Memo with a compact JSON body (app tag, round id, amount, contribution id,
  tranche).
- "mock": no signer / SDK, or the RPC failed. Stored locally only.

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
from urllib.parse import urlsplit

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

    from services import threshold_program as tp

    MEMO_PROGRAM_ID: Any = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
    SOLANA_SDK_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without the SDK
    AsyncClient = None  # type: ignore[assignment]
    Keypair = None  # type: ignore[assignment]
    Pubkey = None  # type: ignore[assignment]
    tp = None  # type: ignore[assignment]
    MEMO_PROGRAM_ID = None
    SOLANA_SDK_AVAILABLE = False

logger = logging.getLogger(__name__)

MEMO_PROGRAM_ADDRESS = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
APP_TAG = "threshold"
STATUS_ON_CHAIN = "submitted_on_chain"
STATUS_MOCK = "mock_not_on_chain"
STATUS_FAILED = "mock_rpc_failed"

RECORD_PROGRAM = "program"
RECORD_MEMO = "memo"
RECORD_MOCK = "mock"
# A donor's own Solana Pay transfer (the payer's signature), see services/solana_pay.py.
RECORD_SOLANA_PAY = "solana_pay"


class ProgramPathSkipped(Exception):
    """The program path cannot be used for this record; fall back to a memo."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ChainNotConfigured(Exception):
    """SOLANA_PROGRAM_ID / signer are not set up for program writes."""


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
    payment_tx: Optional[str] = None,
) -> str:
    """Structured, compact JSON memo (well under the ~566 byte memo limit).

    payment_tx: the donor's own Solana Pay transfer signature, when the
    contribution was paid on chain, so the record links to the payment.
    """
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
    if payment_tx:
        record["payment_tx"] = payment_tx
    return json.dumps(record, separators=(",", ":"), sort_keys=True)


def _run_sync(factory):
    """Run an async RPC call from sync code (FastAPI runs sync routes in a worker thread)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(factory())).result()


_LOCAL_RPC_HOSTS = ("localhost", "127.0.0.1", "::1")


def rpc_is_devnet_or_local(url: Optional[str]) -> bool:
    """Only devnet or a local validator may receive writes; never mainnet (real SOL).

    Judged on the URL's host alone: "devnet" in a query string or path (for
    example ``https://mainnet.example.com/?tag=devnet``) does not count.
    """
    try:
        host = (urlsplit(url or "https://api.devnet.solana.com").hostname or "").lower()
    except ValueError:
        return False
    return "devnet" in host or host in _LOCAL_RPC_HOSTS


def _explorer_cluster() -> str:
    url = (settings.solana_rpc_url or "devnet").lower()
    if "devnet" in url:
        return "devnet"
    if "localhost" in url or "127.0.0.1" in url:
        return "custom"
    return "mainnet-beta"


def explorer_url(tx_hash: Optional[str], on_chain: bool) -> Optional[str]:
    if not tx_hash or not on_chain:
        return None
    return f"https://explorer.solana.com/tx/{tx_hash}?cluster={_explorer_cluster()}"


def record_type_for(status: Optional[str], stored: Optional[str] = None) -> str:
    """record_type of a stored row (rows written before the column existed have none)."""
    if stored in (RECORD_PROGRAM, RECORD_MEMO, RECORD_MOCK, RECORD_SOLANA_PAY):
        return stored
    return RECORD_MEMO if status == STATUS_ON_CHAIN else RECORD_MOCK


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

    @property
    def program_id(self) -> Optional["Pubkey"]:
        """The THRESHOLD program id, only when SOLANA_PROGRAM_ID is a valid pubkey."""
        if not SOLANA_SDK_AVAILABLE:
            return None
        return tp.parse_pubkey(settings.solana_program_id)

    @property
    def program_enabled(self) -> bool:
        return self.program_id is not None and self.is_ready

    @property
    def ledger_mode(self) -> str:
        """Where new records go: "program", "memo" or "mock"."""
        if self.program_enabled:
            return RECORD_PROGRAM
        if self.is_ready:
            return RECORD_MEMO
        return RECORD_MOCK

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
    def _send_instructions(self, instructions: list) -> str:
        """Sign with the service keypair and send; returns the signature."""

        async def send(client):
            blockhash = (await client.get_latest_blockhash()).value.blockhash
            msg = MessageV0.try_compile(
                payer=self.keypair.pubkey(),
                instructions=instructions,
                address_lookup_table_accounts=[],
                recent_blockhash=blockhash,
            )
            tx = VersionedTransaction(msg, [self.keypair])
            return (await client.send_transaction(tx)).value

        return str(self._rpc(send))

    def _send_memo(self, memo: str) -> str:
        ix = Instruction(
            program_id=MEMO_PROGRAM_ID,
            accounts=[AccountMeta(pubkey=self.keypair.pubkey(), is_signer=True, is_writable=True)],
            data=memo.encode("utf-8"),
        )
        return self._send_instructions([ix])

    def _fetch_account_data(self, address: "Pubkey") -> Optional[bytes]:
        async def fetch(client):
            return (await client.get_account_info(address)).value

        info = self._rpc(fetch)
        return bytes(info.data) if info is not None else None

    # ---------------------------------------------------------------- program
    def round_address(self, round_id: str) -> "Pubkey":
        return tp.round_pda(self.program_id, self.keypair.pubkey(), tp.to_u64_id(round_id))

    def fetch_round_state(self, round_id: str):
        """Decoded on-chain FundingRound for a DB round id, or None if not initialized."""
        data = self._fetch_account_data(self.round_address(round_id))
        if not data:
            return None
        return tp.decode_funding_round(data)

    def _record_via_program(self, *, kind: str, round_id: str, amount_usdc: float, tranche: int, contribution_id: Optional[str]) -> str:
        program_id = self.program_id
        authority = self.keypair.pubkey()
        round_address = self.round_address(round_id)
        state = self.fetch_round_state(round_id)
        if state is None:
            raise ProgramPathSkipped("round_not_initialized_on_chain")
        now = int(datetime.now(timezone.utc).timestamp())

        if kind == "contribution":
            if state.status != "open":
                raise ProgramPathSkipped(f"round_{state.status}_on_chain")
            if now >= state.deadline:
                raise ProgramPathSkipped("round_expired_on_chain")
            cid = contribution_id or f"ctb_{uuid.uuid4().hex[:16]}"
            amount = tp.usd_to_cents(amount_usdc)
            if amount <= 0:
                raise ProgramPathSkipped("amount_rounds_to_zero")
            ix, _ = tp.record_contribution_ix(
                program_id,
                authority,
                round_address,
                contribution_id=tp.to_u64_id(cid),
                amount=amount,
                donor_hash=tp.donor_hash_for(cid),
            )
            return self._send_instructions([ix])

        if kind == "disbursement":
            index = int(tranche) - 1  # backend tranches are 1-based, the program's 0-based
            if not 0 <= index < tp.TRANCHE_COUNT or state.next_tranche != index:
                raise ProgramPathSkipped("tranche_out_of_sync_on_chain")
            if index == 0 and state.status != "funded":
                raise ProgramPathSkipped(f"round_{state.status}_on_chain_needs_funded")
            if index > 0 and state.status != "deploying":
                raise ProgramPathSkipped(f"round_{state.status}_on_chain_needs_deploying")
            instructions = []
            if index > 0 and state.progress_reports < index:
                instructions.append(
                    tp.submit_progress_report_ix(
                        program_id, authority, round_address, tp.report_hash_for(round_id, index)
                    )
                )
            instructions.append(tp.disburse_tranche_ix(program_id, authority, round_address, index))
            return self._send_instructions(instructions)

        raise ProgramPathSkipped(f"unsupported_kind_{kind}")

    def initialize_round(
        self,
        *,
        round_id: str,
        region_id: str,
        target_amount_usd: float,
        deadline_unix: int,
        charity_wallets: list,
        tranche_percentages=None,
    ) -> dict:
        """Run initialize_round for a DB round. Idempotent: an existing round is reported, not re-sent."""
        if not self.program_enabled:
            raise ChainNotConfigured(
                "On-chain rounds need SOLANA_PROGRAM_ID (a valid pubkey), a devnet/local SOLANA_RPC_URL "
                "and a funded signer (SOLANA_KEYPAIR or SOLANA_AUTO_AIRDROP=1)."
            )
        percentages = list(tranche_percentages or tp.DEFAULT_TRANCHES)
        address = self.round_address(round_id)
        base = {
            "round_id": round_id,
            "program_round_id": str(tp.to_u64_id(round_id)),
            "round_pda": str(address),
            "program_id": str(self.program_id),
            "authority": self.pubkey,
        }
        existing = self.fetch_round_state(round_id)
        if existing is not None:
            return {
                **base,
                "already_initialized": True,
                "tx_hash": None,
                "explorer_url": None,
                "on_chain_status": existing.status,
                "region_id": existing.region_id,
                "target_amount_cents": existing.target_amount,
                "raised_amount_cents": existing.raised_amount,
                "deadline_unix": existing.deadline,
                "charity_wallets": existing.charity_wallets,
                "tranche_percentages": existing.tranche_percentages,
            }
        region = tp.program_region_id(region_id)
        target = tp.usd_to_cents(target_amount_usd)
        ix, _ = tp.initialize_round_ix(
            self.program_id,
            self.keypair.pubkey(),
            round_id=tp.to_u64_id(round_id),
            region_id=region,
            target_amount=target,
            deadline=int(deadline_unix),
            charity_wallets=charity_wallets,
            tranche_percentages=percentages,
        )
        tx_hash = self._send_instructions([ix])
        return {
            **base,
            "already_initialized": False,
            "tx_hash": tx_hash,
            "explorer_url": explorer_url(tx_hash, True),
            "on_chain_status": "open",
            "region_id": region,
            "target_amount_cents": target,
            "raised_amount_cents": 0,
            "deadline_unix": int(deadline_unix),
            "charity_wallets": [str(w) for w in charity_wallets],
            "tranche_percentages": percentages,
        }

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
        payment_tx: Optional[str] = None,
    ) -> dict:
        memo = build_memo(
            kind=kind,
            round_id=round_id,
            amount_usd=amount_usdc,
            contribution_id=contribution_id,
            tranche=tranche,
            payment_tx=payment_tx,
        )
        tx_hash = f"mock_{uuid.uuid4().hex}"
        status = STATUS_MOCK
        on_chain = False
        record_type = RECORD_MOCK
        fallback_reason: Optional[str] = None

        if self.program_enabled:
            try:
                tx_hash = self._record_via_program(
                    kind=kind,
                    round_id=round_id,
                    amount_usdc=amount_usdc,
                    tranche=tranche,
                    contribution_id=contribution_id,
                )
                status, on_chain, record_type = STATUS_ON_CHAIN, True, RECORD_PROGRAM
                logger.info("THRESHOLD program %s submitted: %s", kind, tx_hash)
            except ProgramPathSkipped as exc:
                fallback_reason = exc.reason
                logger.info("Program path skipped for %s (%s); using a memo", round_id, exc.reason)
            except Exception as exc:
                fallback_reason = "program_tx_failed"
                logger.warning("THRESHOLD program %s failed, falling back to a memo: %s", kind, exc)
        elif settings.solana_program_id and self.program_id is None:
            fallback_reason = "invalid_program_id"

        if record_type != RECORD_PROGRAM and self.is_ready:
            try:
                tx_hash = self._send_memo(memo)
                status, on_chain, record_type = STATUS_ON_CHAIN, True, RECORD_MEMO
                logger.info("Solana memo submitted: %s", tx_hash)
            except Exception as exc:
                logger.warning("Solana memo failed, storing a mock record instead: %s", exc)
                status = STATUS_FAILED

        db.execute(
            text(
                """
                INSERT INTO solana_transactions (
                    tx_hash, from_wallet, to_wallet, amount_usdc, memo,
                    round_id, tranche, timestamp, status, record_type
                ) VALUES (
                    :tx_hash, :from_wallet, :to_wallet, :amount_usdc, :memo,
                    :round_id, :tranche, :timestamp, :status, :record_type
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
                "record_type": record_type,
            },
        )
        return {
            "tx_hash": tx_hash,
            "status": status,
            "on_chain": on_chain,
            "record_type": record_type,
            "fallback_reason": fallback_reason,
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
