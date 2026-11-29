from __future__ import annotations

from app.core.config import settings
from app.integrations.payments.base import PaymentProvider, PaymentProviderError


def get_payment_provider(name: str | None = None) -> PaymentProvider:
    name = (name or settings.PAYMENT_PROVIDER).lower()
    if name == "mock":
        from app.integrations.payments.mock import MockPaymentProvider
        return MockPaymentProvider()
    if name == "razorpay":
        from app.integrations.payments.razorpay import RazorpayProvider
        return RazorpayProvider()
    raise PaymentProviderError(f"Unknown payment provider '{name}'")


__all__ = ["get_payment_provider", "PaymentProvider", "PaymentProviderError"]
