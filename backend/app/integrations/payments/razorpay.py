"""Razorpay adapter (UPI, cards, net banking). Card data never touches this server:
the browser sends it straight to Razorpay Checkout; we only handle order ids,
payment ids and HMAC signatures.

NOTE: written against Razorpay's public REST/webhook contract. It has unit tests
for signature verification and payload parsing, but it has NOT been exercised
against Razorpay's live/test API from this build environment (no credentials,
no outbound access). Run a test-mode payment before going live.
"""
from __future__ import annotations

import json
from typing import Mapping

import httpx

from app.core.config import settings
from app.core.security import constant_time_equals, hmac_sha256_hex
from app.integrations.payments.base import PaymentProviderError, ProviderEvent, ProviderOrder

API = "https://api.razorpay.com/v1"


class RazorpayProvider:
    name = "razorpay"
    is_mock = False

    def __init__(self) -> None:
        if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
            raise PaymentProviderError("RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not configured")
        self._auth = (settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)

    def create_order(self, *, amount_paise: int, currency: str, receipt: str, notes: dict) -> ProviderOrder:
        try:
            resp = httpx.post(f"{API}/orders", auth=self._auth, timeout=15,
                              json={"amount": amount_paise, "currency": currency, "receipt": receipt[:40],
                                    "notes": {k: str(v)[:250] for k, v in notes.items()}})
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"Payment gateway error: {exc}") from exc
        data = resp.json()
        return ProviderOrder(
            order_id=data["id"], amount_paise=data["amount"], currency=data["currency"],
            checkout={"provider": "razorpay", "order_id": data["id"], "amount": data["amount"],
                      "currency": data["currency"], "key_id": settings.RAZORPAY_KEY_ID, "is_mock": False})

    def verify_payment_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool:
        expected = hmac_sha256_hex(settings.RAZORPAY_KEY_SECRET or "", f"{order_id}|{payment_id}".encode())
        return constant_time_equals(expected, signature or "")

    def verify_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> bool:
        secret = settings.RAZORPAY_WEBHOOK_SECRET
        if not secret:
            return False
        return constant_time_equals(hmac_sha256_hex(secret, body), headers.get("x-razorpay-signature", ""))

    def parse_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> ProviderEvent:
        try:
            data = json.loads(body)
            event = data["event"]
            entity = data.get("payload", {}).get("payment", {}).get("entity", {})
            order_entity = data.get("payload", {}).get("order", {}).get("entity", {})
        except (ValueError, KeyError) as exc:
            raise PaymentProviderError("Malformed webhook payload") from exc
        event_id = headers.get("x-razorpay-event-id") or f"{event}:{entity.get('id') or order_entity.get('id')}"
        mapping = {"payment.captured": "payment.succeeded", "order.paid": "payment.succeeded",
                   "payment.failed": "payment.failed", "payment.authorized": "payment.pending"}
        return ProviderEvent(
            event_id=event_id, type=mapping.get(event, "ignored"),
            order_id=entity.get("order_id") or order_entity.get("id"),
            payment_id=entity.get("id"), amount_paise=entity.get("amount") or order_entity.get("amount_paid"),
            failure_reason=entity.get("error_description"), raw=data)

    def refund(self, *, payment_id: str, amount_paise: int, notes: dict) -> str:
        try:
            resp = httpx.post(f"{API}/payments/{payment_id}/refund", auth=self._auth, timeout=15,
                              json={"amount": amount_paise, "notes": {k: str(v)[:250] for k, v in notes.items()}})
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"Refund failed: {exc}") from exc
        return resp.json()["id"]
