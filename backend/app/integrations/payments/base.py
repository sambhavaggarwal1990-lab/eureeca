from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Protocol


@dataclass
class ProviderOrder:
    order_id: str
    amount_paise: int
    currency: str
    checkout: dict = field(default_factory=dict)  # public data the frontend needs to open checkout


@dataclass
class ProviderEvent:
    event_id: str
    type: str  # payment.succeeded | payment.failed | payment.pending | ignored
    order_id: str | None = None
    payment_id: str | None = None
    amount_paise: int | None = None
    failure_reason: str | None = None
    raw: dict = field(default_factory=dict)


class PaymentProviderError(Exception):
    pass


class PaymentProvider(Protocol):
    name: str
    is_mock: bool

    def create_order(self, *, amount_paise: int, currency: str, receipt: str, notes: dict) -> ProviderOrder: ...

    def verify_payment_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool: ...

    def verify_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> bool: ...

    def parse_webhook(self, *, body: bytes, headers: Mapping[str, str]) -> ProviderEvent: ...

    def refund(self, *, payment_id: str, amount_paise: int, notes: dict) -> str: ...
