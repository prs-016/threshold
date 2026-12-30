"""Stripe payments for funding-round contributions.

- STRIPE_SECRET_KEY set (test-mode key): creates a real test-mode PaymentIntent
  and returns its client_secret for Stripe.js to confirm. The round's raised
  amount only moves when Stripe's webhook reports payment_intent.succeeded.
- No key: records a clearly labelled demo pledge (status "demo_pledge"). No
  money moves and nothing claims a payment "succeeded".
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import settings

try:  # optional dependency
    import stripe
except ImportError:  # pragma: no cover
    stripe = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

STATUS_DEMO = "demo_pledge"
TEST_KEY_PREFIXES = ("sk_test_", "rk_test_")


class StripeConfigError(RuntimeError):
    pass


class StripeService:
    @property
    def live_mode_enabled(self) -> bool:
        """True when a usable test-mode secret key is configured."""
        key = settings.stripe_secret_key
        if not key or stripe is None:
            return False
        if not key.startswith(TEST_KEY_PREFIXES):
            logger.error("STRIPE_SECRET_KEY is not a test-mode key; refusing to create real charges. Using demo pledges.")
            return False
        return True

    @staticmethod
    def _donor_hash(donor_email: Optional[str]) -> Optional[str]:
        if not donor_email:
            return None
        return hashlib.sha256(donor_email.strip().lower().encode("utf-8")).hexdigest()

    def _insert(self, db: Session, *, pi_id: str, amount_usd: float, donor_hash: Optional[str], round_id: str, status: str) -> None:
        db.execute(
            text(
                """
                INSERT INTO stripe_transactions (
                    payment_intent_id, amount_usd, donor_email_hash, round_id, status, created_at
                ) VALUES (
                    :payment_intent_id, :amount_usd, :donor_email_hash, :round_id, :status, :created_at
                )
                """
            ),
            {
                "payment_intent_id": pi_id,
                "amount_usd": amount_usd,
                "donor_email_hash": donor_hash,
                "round_id": round_id,
                "status": status,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def create_payment_intent(
        self,
        db: Session,
        *,
        round_id: str,
        amount_usd: float,
        donor_email: Optional[str],
        contribution_id: str,
    ) -> dict:
        donor_hash = self._donor_hash(donor_email)

        if not self.live_mode_enabled:
            pi_id = f"demo_{uuid.uuid4().hex[:24]}"
            self._insert(db, pi_id=pi_id, amount_usd=amount_usd, donor_hash=donor_hash, round_id=round_id, status=STATUS_DEMO)
            return {"id": pi_id, "status": STATUS_DEMO, "client_secret": None, "mode": "demo"}

        client = stripe.StripeClient(settings.stripe_secret_key)
        intent = client.v1.payment_intents.create(
            params={
                "amount": int(round(amount_usd * 100)),
                "currency": "usd",
                "automatic_payment_methods": {"enabled": True},
                "description": f"THRESHOLD contribution to {round_id}",
                "metadata": {"app": "threshold", "round_id": round_id, "contribution_id": contribution_id},
            },
            options={"idempotency_key": contribution_id},
        )
        self._insert(db, pi_id=intent.id, amount_usd=amount_usd, donor_hash=donor_hash, round_id=round_id, status=intent.status)
        return {"id": intent.id, "status": intent.status, "client_secret": intent.client_secret, "mode": "stripe_test"}

    def parse_webhook(self, payload: bytes, sig_header: Optional[str]) -> Any:
        if stripe is None or not settings.stripe_webhook_secret:
            raise StripeConfigError("Stripe webhooks are not configured (STRIPE_WEBHOOK_SECRET is empty).")
        event = stripe.Webhook.construct_event(payload, sig_header, settings.stripe_webhook_secret)
        # StripeObject is not a dict in stripe>=13 (no .get()); hand callers plain dicts.
        return event.to_dict() if hasattr(event, "to_dict") else event


stripe_service = StripeService()
