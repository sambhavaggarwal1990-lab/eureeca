"""Centralised, configurable commission / tax / payout calculation (SRS FR-06, AC-08).

This is the ONLY place money is split. Everything else (payments, ledger, payouts,
analytics) reads the snapshot stored on the Payment row.

SRS rule: commission 23% for transactions up to INR 1,000, 27% above; 3% of each
transaction allocated to taxes; the remainder goes to the teacher.

Open ambiguity (docs/ASSUMPTIONS.md): the SRS does not say what the 3% is a
percentage *of*. Both readings are supported by `tax_basis`:
  * "gross"      (default, literal "3% of each transaction"): tax = 3% x gross
  * "commission" : tax = 3% x commission
and `tax_deducted_from_teacher` says who bears it (default True: payout = gross -
commission - tax; False: the platform absorbs it out of its commission).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Unprocessable
from app.models import CommissionConfig

PAISE = Decimal("0.01")
HUNDRED = Decimal(100)
TAX_BASES = ("gross", "commission")


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(PAISE, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CommissionRules:
    threshold: Decimal
    rate_low: Decimal
    rate_high: Decimal
    tax_rate: Decimal
    tax_basis: str = "gross"
    tax_deducted_from_teacher: bool = True

    def __post_init__(self):
        for name in ("rate_low", "rate_high", "tax_rate"):
            v = getattr(self, name)
            if not (Decimal(0) <= v <= HUNDRED):
                raise ValueError(f"{name} must be between 0 and 100")
        if self.threshold < 0:
            raise ValueError("threshold must be >= 0")
        if self.tax_basis not in TAX_BASES:
            raise ValueError(f"tax_basis must be one of {TAX_BASES}")


@dataclass(frozen=True)
class Split:
    gross: Decimal
    commission_rate: Decimal
    commission_amount: Decimal
    tax_rate: Decimal
    tax_basis: str
    tax_amount: Decimal
    teacher_payout: Decimal


def default_rules() -> CommissionRules:
    return CommissionRules(
        threshold=Decimal(settings.COMMISSION_THRESHOLD_INR),
        rate_low=Decimal(settings.COMMISSION_RATE_LOW_PERCENT),
        rate_high=Decimal(settings.COMMISSION_RATE_HIGH_PERCENT),
        tax_rate=Decimal(settings.TAX_RATE_PERCENT),
        tax_basis=settings.TAX_BASIS,
        tax_deducted_from_teacher=settings.TAX_DEDUCTED_FROM_TEACHER,
    )


def calculate_split(gross, rules: CommissionRules) -> Split:
    gross = money(gross)
    if gross <= 0:
        raise ValueError("Amount must be positive")
    rate = rules.rate_low if gross <= rules.threshold else rules.rate_high  # "up to INR 1,000" is inclusive
    commission = money(gross * rate / HUNDRED)
    base = gross if rules.tax_basis == "gross" else commission
    tax = money(base * rules.tax_rate / HUNDRED)
    payout = gross - commission - (tax if rules.tax_deducted_from_teacher else Decimal(0))
    if payout < 0:
        raise ValueError("Configured rates leave a negative teacher payout")
    return Split(gross, rate, commission, rules.tax_rate, rules.tax_basis, tax, payout)


# ---- DB-backed active configuration ------------------------------------------------
def rules_from_row(row: CommissionConfig) -> CommissionRules:
    return CommissionRules(Decimal(row.threshold_amount), Decimal(row.rate_low_percent),
                           Decimal(row.rate_high_percent), Decimal(row.tax_rate_percent),
                           row.tax_basis, row.tax_deducted_from_teacher)


def get_active_config(db: Session) -> CommissionConfig:
    row = db.scalar(select(CommissionConfig).where(CommissionConfig.is_active.is_(True))
                    .order_by(CommissionConfig.created_at.desc()).limit(1))
    if row is None:
        d = default_rules()
        row = CommissionConfig(threshold_amount=d.threshold, rate_low_percent=d.rate_low,
                               rate_high_percent=d.rate_high, tax_rate_percent=d.tax_rate,
                               tax_basis=d.tax_basis, tax_deducted_from_teacher=d.tax_deducted_from_teacher,
                               is_active=True, note="Seeded from environment defaults")
        db.add(row)
        db.flush()
    return row


def get_active_rules(db: Session) -> CommissionRules:
    return rules_from_row(get_active_config(db))


def set_active_config(db: Session, *, admin_id, threshold, rate_low, rate_high, tax_rate, tax_basis,
                      tax_deducted_from_teacher: bool, note: str | None) -> CommissionConfig:
    try:
        rules = CommissionRules(Decimal(str(threshold)), Decimal(str(rate_low)), Decimal(str(rate_high)),
                                Decimal(str(tax_rate)), tax_basis, tax_deducted_from_teacher)
        # make sure the extremes of the configured price range still give a valid split
        calculate_split(Decimal(settings.MIN_CLASS_PRICE_INR), rules)
        calculate_split(Decimal(max(settings.MAX_CLASS_PRICE_INR, 1)), rules)
    except ValueError as exc:
        raise Unprocessable(str(exc)) from exc
    for old in db.scalars(select(CommissionConfig).where(CommissionConfig.is_active.is_(True))):
        old.is_active = False
    row = CommissionConfig(threshold_amount=rules.threshold, rate_low_percent=rules.rate_low,
                           rate_high_percent=rules.rate_high, tax_rate_percent=rules.tax_rate,
                           tax_basis=rules.tax_basis, tax_deducted_from_teacher=tax_deducted_from_teacher,
                           is_active=True, created_by_id=admin_id, note=note)
    db.add(row)
    db.flush()
    return row
