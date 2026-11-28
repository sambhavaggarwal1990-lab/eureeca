from decimal import Decimal
from app.main import commission_breakdown

def test_commission_at_threshold():
    rate, commission, tax, payout = commission_breakdown(Decimal('1000.00'))
    assert rate == Decimal('23.00')
    assert commission == Decimal('230.00')
    assert tax == Decimal('30.00')
    assert payout == Decimal('740.00')

def test_commission_above_threshold():
    rate, commission, tax, payout = commission_breakdown(Decimal('1001.00'))
    assert rate == Decimal('27.00')
    assert commission == Decimal('270.27')
    assert tax == Decimal('30.03')
    assert payout == Decimal('700.70')
