"""Mock payment provider for local development and tests.

IMPORTANT: this moves NO money. Every order/payment id is prefixed `mock_` and
every Payment row created through it carries is_mock=True. It still exercises
the real code path: events are HMAC-signed and delivered through the same
webhook handler as a production gateway would use, so idempotency, signature
verification and retries are genuinely tested.
"""
from __future__ import annotations

import json
import secrets
import uuid
from typing import Mapping

from app.core.config import settings
from app.core.security import constant_time_equals, hmac_sha256_hex
from app.integrations.payments.base import PaymentProviderError, ProviderEvent, ProviderOrder

SIGNATURE_HEADER = "x-mock-signature"


class MockPaymentProvider:
    name = "mock"
    is_mock = True

    @property
    def _secret(self) -> str:
        return "mock-gateway::" + settings.SECRET_KEY

    def create_order(self, *, amount_paise: int, currency: str, receipt: str, notes: dict) -> ProviderOrder:
        order_id = f"mock_order_{secrets.token_hex(8)}"
        return ProviderOrder(
            order_id=order_id, amount_paise=amount_paise, currency=currency,
            checkout={"provider": "mock", "order_id": order_id, "amount": amount_paise, "currency": currency,
                      "is_mock": True,
                      "notice": "TEST MODE: no real money is charged. This simulates a payment gateway."},
        )

    def sign(self, body: bytes) -> str:
        return hmac_sha256_hex(self._secret, body)

    def verify_payment_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool:
        expected = hmac_sha256_hex(self._secret, f"{order_id}|{payment_id}".encode())
        return constant_time_equals(expected, signature or "")

    def verify_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> bool:
        sig = headers.get(SIGNATURE_HEADER, "")
        return constant_time_equals(self.sign(body), sig)

    def parse_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        try:
            data = json.loads(body)
            return ProviderEvent(
                event_id=data["id"], type=data["type"], order_id=data.get("order_id"),
                payment_id=data.get("payment_id"), amount_paise=data.get("amount_paise"),
                failure_reason=data.get("failure_reason"), raw=data)
        except (ValueError, KeyError) as exc:
            raise PaymentProviderError("Malformed webhook payload") from exc

    def refund(self, *, payment_id: str, amount_paise: int, notes: dict) -> str:
        return f"mock_refund_{secrets.token_hex(6)}"

    # ---- test/dev helper: build a signed event exactly like a gateway would send ----
    def build_event(self, *, event_type: str, order_id: str, amount_paise: int, payment_id: str | None = None,
                    event_id: str | None = None, failure_reason: str | None = None) -> tuple[bytes, dict[str, str]]:
        payload = {
            "id": event_id or f"mock_evt_{uuid.uuid4().hex[:16]}", "type": event_type, "order_id": order_id,
            "payment_id": payment_id or f"mock_pay_{secrets.token_hex(8)}", "amount_paise": amount_paise,
            "failure_reason": failure_reason,
        }
        body = json.dumps(payload, sort_keys=True).encode()
        return body, {SIGNATURE_HEADER: self.sign(body)}
