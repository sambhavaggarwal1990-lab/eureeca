from decimal import Decimal as D

import pytest

from app.services.commission import CommissionRules, calculate_split, default_rules, set_active_config, get_active_rules
from app.core.errors import Unprocessable

RULES = CommissionRules(D(1000), D(23), D(27), D(3), "gross", True)


def test_low_tier_exact_amounts():
    s = calculate_split(D(100), RULES)
    assert (s.commission_rate, s.commission_amount, s.tax_amount, s.teacher_payout) == (D(23), D("23.00"), D("3.00"), D("74.00"))


def test_threshold_is_inclusive_up_to_1000():
    assert calculate_split(D(1000), RULES).commission_rate == D(23)
    assert calculate_split(D("1000.01"), RULES).commission_rate == D(27)


def test_high_tier():
    s = calculate_split(D(2000), RULES)
    assert (s.commission_amount, s.tax_amount, s.teacher_payout) == (D("540.00"), D("60.00"), D("1400.00"))


def test_tax_on_commission_basis():
    r = CommissionRules(D(1000), D(23), D(27), D(3), "commission", True)
    s = calculate_split(D(100), r)
    assert s.commission_amount == D("23.00") and s.tax_amount == D("0.69") and s.teacher_payout == D("76.31")


def test_platform_bears_tax():
    r = CommissionRules(D(1000), D(23), D(27), D(3), "gross", False)
    s = calculate_split(D(100), r)
    assert s.teacher_payout == D("77.00") and s.tax_amount == D("3.00")


@pytest.mark.parametrize("amount", ["29", "33.33", "99.99", "199", "1000", "1234.56", "0.01"])
def test_split_always_adds_up_and_rounds_to_paise(amount):
    s = calculate_split(D(amount), RULES)
    assert s.commission_amount + s.tax_amount + s.teacher_payout == s.gross
    for v in (s.commission_amount, s.tax_amount, s.teacher_payout):
        assert v == v.quantize(D("0.01"))


def test_invalid_inputs():
    with pytest.raises(ValueError):
        calculate_split(D(0), RULES)
    with pytest.raises(ValueError):
        CommissionRules(D(1000), D(23), D(120), D(3))
    with pytest.raises(ValueError):
        calculate_split(D(100), CommissionRules(D(1000), D(60), D(60), D(50), "gross", True))


def test_defaults_match_srs():
    d = default_rules()
    assert (d.threshold, d.rate_low, d.rate_high, d.tax_rate) == (D(1000), D(23), D(27), D(3))


def test_db_config_changes_apply_to_new_calculations(db):
    set_active_config(db, admin_id=None, threshold=500, rate_low=10, rate_high=20, tax_rate=5, tax_basis="commission",
                      tax_deducted_from_teacher=True, note="t")
    db.commit()
    rules = get_active_rules(db)
    assert calculate_split(D(600), rules).commission_rate == D(20)
    with pytest.raises(Unprocessable):
        set_active_config(db, admin_id=None, threshold=500, rate_low=90, rate_high=90, tax_rate=50, tax_basis="gross",
                          tax_deducted_from_teacher=True, note=None)
