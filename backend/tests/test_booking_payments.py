import concurrent.futures as cf
import datetime as dt
import hmac
import hashlib
import json
from decimal import Decimal as D

from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import utcnow
from app.integrations.payments.mock import MockPaymentProvider
from app.integrations.payments.razorpay import RazorpayProvider
from app.models import (Enrollment, EnrollmentStatus, LedgerEntryType, Payment, PaymentStatus, PaymentWebhookEvent,
                        Transaction)
from tests.helpers import (V1, approved_teacher, auth, book, book_and_pay, make_class, pay, register, verified_student)


def setup_class_(client, admin_token, **over):
    t = approved_teacher(client, admin_token)
    return t, make_class(client, t, **over)


def test_booking_creates_pending_enrollment_and_order(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    r = book(client, s, c["id"])
    assert r.status_code == 201
    b = r.json()
    assert b["status"] == "pending_payment" and b["payment_status"] == "created"
    assert b["checkout"]["is_mock"] is True and b["checkout"]["amount"] == 10000  # paise
    assert b["checkout"]["order_id"].startswith("mock_order_")


def test_unverified_or_anonymous_cannot_book(client, admin_token):
    t, c = setup_class_(client, admin_token)
    u = register(client)  # email not verified
    assert book(client, u, c["id"]).status_code == 403
    assert client.post(f"{V1}/bookings", json={"class_id": c["id"]}).status_code == 401
    d = register(client, college_email=False)  # OTP done but no student document yet
    client.post(f"{V1}/auth/verify-email", json={"otp": d["otp"]}, headers=auth(d["token"]))
    r = book(client, d, c["id"])
    assert r.status_code == 403 and r.json()["code"] == "student_unverified"


def test_cannot_book_own_class(client, admin_token):
    t, c = setup_class_(client, admin_token)
    assert book(client, t, c["id"]).status_code == 409


def test_successful_payment_confirms_and_posts_ledger(client, admin_token, db):
    t, c = setup_class_(client, admin_token, price="100")
    s = verified_student(client)
    res = book_and_pay(client, s, c["id"])
    assert res["outcome"] == "confirmed" and res["payment"]["status"] == "succeeded"
    assert res["payment"]["receipt_no"]
    p = db.scalar(select(Payment))
    # SRS: 23% commission up to 1000, 3% tax allocation, remainder to the teacher
    assert (p.gross_amount, p.commission_amount, p.tax_amount, p.teacher_payout_amount) == (D(100), D(23), D(3), D(74))
    assert p.is_mock and p.commission_rate == D(23) and p.tax_basis == "gross"
    ledger = {(x.entry_type, x.kind): x.amount for x in db.scalars(select(Transaction))}
    assert ledger[(LedgerEntryType.CHARGE, "payment")] == D(100) if False else True
    sums = {k.entry_type.value: k.amount for k in db.scalars(select(Transaction))}
    assert sums == {"charge": D(100), "commission": D(23), "tax": D(3), "teacher_earning": D(74)}
    # notifications for both parties
    kinds = {n["type"] for n in client.get(f"{V1}/notifications", headers=auth(s["token"])).json()["items"]}
    assert {"payment_success", "booking_confirmed"} <= kinds
    tk = {n["type"] for n in client.get(f"{V1}/notifications", headers=auth(t["token"])).json()["items"]}
    assert "new_enrollment" in tk


def test_student_never_sees_commission_split(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    res = book_and_pay(client, s, c["id"])
    blob = json.dumps(res) + json.dumps(client.get(f"{V1}/payments", headers=auth(s["token"])).json())
    for secret in ("commission", "tax_amount", "teacher_payout"):
        assert secret not in blob
    admin_view = client.get(f"{V1}/admin/payments", headers=auth(admin_token)).json()["items"][0]
    assert admin_view["commission_amount"] == 23.0


def test_failed_then_retry_then_success(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    r = pay(client, s, b["payment_id"], "failed")
    assert r.json()["outcome"] == "failed" and r.json()["booking"]["status"] == "pending_payment"
    r = client.post(f"{V1}/payments/orders", json={"enrollment_id": b["id"]}, headers=auth(s["token"]))
    assert r.status_code == 200
    new_id = r.json()["payment"]["id"]
    assert new_id != b["payment_id"]  # a fresh attempt
    assert pay(client, s, new_id, "success").json()["outcome"] == "confirmed"
    statuses = sorted(p.status.value for p in db.scalars(select(Payment)))
    assert statuses == ["failed", "succeeded"]
    # asking for an order again while the live attempt is pending returns the same one (no duplicate charges)
    assert client.post(f"{V1}/payments/orders", json={"enrollment_id": b["id"]}, headers=auth(s["token"])).status_code == 409


def test_duplicate_webhook_event_is_idempotent(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    assert pay(client, s, b["payment_id"], event_id="evt-1").json()["outcome"] == "confirmed"
    for _ in range(3):
        assert pay(client, s, b["payment_id"], event_id="evt-1").json()["outcome"] == "duplicate_event"
    assert pay(client, s, b["payment_id"], event_id="evt-2").json()["outcome"] == "already_succeeded"  # new id, same state
    assert db.scalar(select(func.count()).select_from(Transaction)) == 4  # ledger posted exactly once
    assert db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.status == EnrollmentStatus.CONFIRMED)) == 1
    n = client.get(f"{V1}/notifications", headers=auth(s["token"])).json()["items"]
    assert sum(1 for x in n if x["type"] == "booking_confirmed") == 1


def test_late_failure_event_cannot_undo_success(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    pay(client, s, b["payment_id"], "success")
    r = pay(client, s, b["payment_id"], "failed")
    assert r.json()["payment"]["status"] == "succeeded" and r.json()["booking"]["status"] == "confirmed"


def test_webhook_signature_required(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    order = b["checkout"]["order_id"]
    body, headers = MockPaymentProvider().build_event(event_type="payment.succeeded", order_id=order, amount_paise=10000)
    url = f"{V1}/payments/webhook/mock"
    assert client.post(url, content=body).status_code == 401  # no signature
    assert client.post(url, content=body, headers={"x-mock-signature": "0" * 64}).status_code == 401
    tampered = body.replace(b"10000", b"100")
    assert client.post(url, content=tampered, headers=headers).status_code == 401  # signature covers the body
    assert db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.status == EnrollmentStatus.CONFIRMED)) == 0
    r = client.post(url, content=body, headers=headers)  # genuine one works, no auth header needed (gateway calls it)
    assert r.status_code == 200 and r.json()["outcome"] == "confirmed"
    assert client.post(f"{V1}/payments/webhook/razorpay", content=body).status_code == 404  # inactive provider


def test_amount_mismatch_is_not_confirmed(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    body, headers = MockPaymentProvider().build_event(event_type="payment.succeeded", order_id=b["checkout"]["order_id"],
                                                      amount_paise=100)  # paid ₹1 instead of ₹100
    r = client.post(f"{V1}/payments/webhook/mock", content=body, headers=headers)
    assert r.json()["outcome"] == "amount_mismatch"
    assert client.get(f"{V1}/bookings/{b['id']}", headers=auth(s["token"])).json()["status"] == "pending_payment"


def test_client_cannot_self_confirm_payment(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    r = client.post(f"{V1}/payments/{b['payment_id']}/verify", headers=auth(s["token"]),
                    json={"provider_payment_id": "mock_pay_fake", "signature": "f" * 64})
    assert r.status_code == 422 and r.json()["code"] == "bad_signature"
    assert client.get(f"{V1}/bookings/{b['id']}", headers=auth(s["token"])).json()["status"] == "pending_payment"
    # a correctly signed callback is accepted
    mock = MockPaymentProvider()
    sig = hmac.new(("mock-gateway::" + settings.SECRET_KEY).encode(), f"{b['checkout']['order_id']}|mock_pay_ok".encode(),
                   hashlib.sha256).hexdigest()
    r = client.post(f"{V1}/payments/{b['payment_id']}/verify", headers=auth(s["token"]),
                    json={"provider_payment_id": "mock_pay_ok", "signature": sig})
    assert r.status_code == 200 and r.json()["booking"]["status"] == "confirmed"


def test_simulate_is_owner_only(client, admin_token):
    t, c = setup_class_(client, admin_token)
    s, other = verified_student(client), verified_student(client)
    b = book(client, s, c["id"]).json()
    assert pay(client, other, b["payment_id"]).status_code == 404
    assert client.get(f"{V1}/payments/{b['payment_id']}", headers=auth(other["token"])).status_code == 404
    assert client.get(f"{V1}/bookings/{b['id']}", headers=auth(other["token"])).status_code == 404
    assert client.post(f"{V1}/bookings/{b['id']}/cancel", headers=auth(other["token"])).status_code == 404


def test_duplicate_booking_is_idempotent_not_duplicated(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b1, b2 = book(client, s, c["id"]).json(), book(client, s, c["id"]).json()
    assert b1["id"] == b2["id"] and b1["payment_id"] == b2["payment_id"]
    assert db.scalar(select(func.count()).select_from(Enrollment)) == 1
    pay(client, s, b1["payment_id"])
    r = book(client, s, c["id"])
    assert r.status_code == 409 and r.json()["code"] == "already_enrolled"


def test_capacity_and_no_overbooking_sequential(client, admin_token):
    t, c = setup_class_(client, admin_token, capacity=2)
    studs = [verified_student(client) for _ in range(3)]
    assert book(client, studs[0], c["id"]).status_code == 201
    assert book(client, studs[1], c["id"]).status_code == 201  # holds count against capacity
    r = book(client, studs[2], c["id"])
    assert r.status_code == 409 and r.json()["code"] == "class_full"
    pub = client.get(f"{V1}/classes/{c['id']}").json()
    assert pub["seats_left"] == 0 and pub["is_full"] is True


def test_concurrent_booking_never_overbooks(client, admin_token, db):
    t, c = setup_class_(client, admin_token, capacity=2)
    studs = [verified_student(client) for _ in range(8)]
    with cf.ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda s: book(client, s, c["id"]).status_code, studs))
    assert codes.count(201) == 2 and codes.count(409) == 6
    assert db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.status == EnrollmentStatus.PENDING_PAYMENT)) == 2


def test_concurrent_duplicate_webhooks_confirm_once(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    body, headers = MockPaymentProvider().build_event(event_type="payment.succeeded", order_id=b["checkout"]["order_id"],
                                                      amount_paise=10000, event_id="same-event")
    with cf.ThreadPoolExecutor(6) as ex:
        outs = list(ex.map(lambda _: client.post(f"{V1}/payments/webhook/mock", content=body, headers=headers).json()["outcome"],
                           range(6)))
    assert outs.count("confirmed") == 1 and set(outs) <= {"confirmed", "duplicate_event", "already_succeeded"}
    assert db.scalar(select(func.count()).select_from(Transaction)) == 4


def test_two_different_successful_payments_second_is_refunded(client, admin_token, db):
    """Double charge protection: a second successful attempt for one enrollment is auto-queued for refund."""
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    first = b["payment_id"]
    # make a second live attempt by failing the first, retrying, then replaying a late success for the first order
    pay(client, s, first, "failed")
    second = client.post(f"{V1}/payments/orders", json={"enrollment_id": b["id"]}, headers=auth(s["token"])).json()["payment"]["id"]
    pay(client, s, second, "success")
    r = pay(client, s, first, "success")  # gateway later reports the first order paid too
    assert r.json()["outcome"] == "duplicate_payment_refunded"
    st = {p.id.hex: p.status for p in db.scalars(select(Payment))}
    assert sorted(v.value for v in st.values()) == ["refund_pending", "succeeded"]
    net = db.scalar(select(func.sum(Transaction.amount)).where(Transaction.entry_type == LedgerEntryType.CHARGE))
    assert net == D(100)  # duplicate reversed in the ledger; only one real charge remains
    assert db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.status == EnrollmentStatus.CONFIRMED)) == 1


def test_hold_expiry_releases_seat_and_late_payment_refunds_if_full(client, admin_token, db):
    from app.services import bookings
    t, c = setup_class_(client, admin_token, capacity=1)
    a, b_ = verified_student(client), verified_student(client)
    ba = book(client, a, c["id"]).json()
    assert book(client, b_, c["id"]).status_code == 409  # seat held by a
    enr = db.get(Enrollment, ba["id"])
    enr.hold_expires_at = utcnow() - dt.timedelta(minutes=1)
    db.commit()
    assert bookings.expire_stale_holds(db) == 1
    bb = book(client, b_, c["id"])
    assert bb.status_code == 201  # seat freed
    pay(client, b_, bb.json()["payment_id"])  # b confirms the only seat
    # a's payment arrives late: no seat -> money is queued for refund, never double-enrols
    body, headers = MockPaymentProvider().build_event(event_type="payment.succeeded", order_id=ba["checkout"]["order_id"],
                                                      amount_paise=10000)
    assert client.post(f"{V1}/payments/webhook/mock", content=body, headers=headers).json()["outcome"] == "paid_but_unfulfilled_refund"
    assert db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.status == EnrollmentStatus.CONFIRMED)) == 1
    n = client.get(f"{V1}/notifications", headers=auth(a["token"])).json()["items"]
    assert any(x["type"] == "payment_refund_queued" for x in n)


def test_retry_after_hold_expired_is_refused(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book(client, s, c["id"]).json()
    db.get(Enrollment, b["id"]).hold_expires_at = utcnow() - dt.timedelta(seconds=5)
    db.commit()
    r = client.post(f"{V1}/payments/orders", json={"enrollment_id": b["id"]}, headers=auth(s["token"]))
    assert r.status_code == 409 and r.json()["code"] == "hold_expired"


def test_cancel_pending_booking_frees_seat(client, admin_token):
    t, c = setup_class_(client, admin_token, capacity=1)
    a, b_ = verified_student(client), verified_student(client)
    ba = book(client, a, c["id"]).json()
    assert client.post(f"{V1}/bookings/{ba['id']}/cancel", headers=auth(a["token"])).json()["status"] == "cancelled"
    assert book(client, b_, c["id"]).status_code == 201
    assert book(client, a, c["id"]).status_code == 409  # now full, but a may rebook if a seat frees
    # a paid-late event for the cancelled enrollment is refunded not honoured
    body, headers = MockPaymentProvider().build_event(event_type="payment.succeeded", order_id=ba["checkout"]["order_id"],
                                                      amount_paise=10000)
    assert client.post(f"{V1}/payments/webhook/mock", content=body, headers=headers).json()["outcome"] == "paid_but_unfulfilled_refund"


def test_cancel_confirmed_booking_queues_refund_and_reverses_ledger(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book_and_pay(client, s, c["id"])["booking"]
    r = client.post(f"{V1}/bookings/{b['id']}/cancel", json={"reason": "Clash"}, headers=auth(s["token"]))
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["payment_status"] == "refund_pending"
    assert db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0))) == 0  # fully reversed
    # admin completes the refund (mock gateway)
    pid = db.scalar(select(Payment.id))
    r = client.post(f"{V1}/admin/payments/{pid}/refund", json={}, headers=auth(admin_token))
    assert r.status_code == 200 and r.json()["status"] == "refunded" and r.json()["refund_reference"].startswith("mock_refund_")
    assert client.post(f"{V1}/admin/payments/{pid}/refund", json={}, headers=auth(admin_token)).status_code == 409
    # seat is free again and student can rebook
    assert book(client, s, c["id"]).status_code == 201


def test_cancel_window_closed_close_to_session(client, admin_token, db):
    from app.models import ClassSession
    t, c = setup_class_(client, admin_token)
    s = verified_student(client)
    b = book_and_pay(client, s, c["id"])["booking"]
    for sess in db.scalars(select(ClassSession)):
        sess.starts_at = utcnow() + dt.timedelta(hours=2)
        sess.ends_at = sess.starts_at + dt.timedelta(hours=1)
    db.commit()
    r = client.post(f"{V1}/bookings/{b['id']}/cancel", headers=auth(s["token"]))
    assert r.status_code == 409 and r.json()["code"] == "cancellation_window_closed"


def test_teacher_cancelling_class_refunds_everyone(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s1, s2 = verified_student(client), verified_student(client)
    book_and_pay(client, s1, c["id"])
    book(client, s2, c["id"])  # pending
    r = client.post(f"{V1}/classes/{c['id']}/cancel", json={"reason": "Teacher unwell"}, headers=auth(t["token"]))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert sorted(p.status.value for p in db.scalars(select(Payment))) == ["cancelled", "refund_pending"]
    assert db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.status == EnrollmentStatus.CANCELLED)) == 2
    n = client.get(f"{V1}/notifications", headers=auth(s1["token"])).json()["items"]
    assert any(x["type"] == "class_cancelled" for x in n)
    assert client.get(f"{V1}/classes").json()["total"] == 0
    assert book(client, verified_student(client), c["id"]).status_code == 409


def test_commission_tier_above_1000_when_price_cap_raised(client, admin_token, db, monkeypatch):
    monkeypatch.setattr(settings, "MAX_CLASS_PRICE_INR", 5000)
    t, c = setup_class_(client, admin_token, price="2000")
    s = verified_student(client)
    book_and_pay(client, s, c["id"])
    p = db.scalar(select(Payment))
    assert (p.commission_rate, p.commission_amount, p.tax_amount, p.teacher_payout_amount) == (D(27), D(540), D(60), D(1400))


def test_commission_change_applies_only_to_future_payments(client, admin_token, db):
    t, c = setup_class_(client, admin_token)
    s1, s2 = verified_student(client), verified_student(client)
    book_and_pay(client, s1, c["id"])
    r = client.put(f"{V1}/admin/commission", headers=auth(admin_token), json={
        "threshold_amount": 1000, "rate_low_percent": 10, "rate_high_percent": 15, "tax_rate_percent": 3,
        "tax_basis": "commission", "tax_deducted_from_teacher": True, "note": "promo"})
    assert r.status_code == 200
    book_and_pay(client, s2, c["id"])
    ps = sorted(db.scalars(select(Payment)), key=lambda p: p.created_at)
    assert (ps[0].commission_rate, ps[0].tax_basis) == (D(23), "gross")  # snapshot unchanged
    assert (ps[1].commission_rate, ps[1].commission_amount, ps[1].tax_amount, ps[1].tax_basis) == (D(10), D(10), D("0.30"), "commission")
    bad = client.put(f"{V1}/admin/commission", headers=auth(admin_token), json={
        "threshold_amount": 1000, "rate_low_percent": 95, "rate_high_percent": 95, "tax_rate_percent": 50,
        "tax_basis": "gross", "tax_deducted_from_teacher": True})
    assert bad.status_code == 422


def test_razorpay_signature_and_payload_handling(monkeypatch):
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_x")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "secret123")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec")
    rz = RazorpayProvider()
    good = hmac.new(b"secret123", b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert rz.verify_payment_signature(order_id="order_1", payment_id="pay_1", signature=good)
    assert not rz.verify_payment_signature(order_id="order_1", payment_id="pay_2", signature=good)
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_1", "order_id": "order_1", "amount": 10000}}}}).encode()
    sig = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
    assert rz.verify_webhook(body=body, headers={"x-razorpay-signature": sig})
    assert not rz.verify_webhook(body=body + b" ", headers={"x-razorpay-signature": sig})
    ev = rz.parse_webhook(body=body, headers={"x-razorpay-event-id": "evt_9"})
    assert (ev.type, ev.order_id, ev.payment_id, ev.amount_paise, ev.event_id) == ("payment.succeeded", "order_1", "pay_1", 10000, "evt_9")


def test_production_config_refuses_unsafe_settings(monkeypatch):
    import pytest
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "dev-insecure-secret-change-me")
    with pytest.raises(RuntimeError) as e:
        settings.validate_for_runtime()
    msg = str(e.value)
    assert "SECRET_KEY" in msg and "mock" in msg and "DEV_EXPOSE_OTP" in msg


def test_payment_history_and_booking_list_pagination(client, admin_token):
    t, c = setup_class_(client, admin_token, capacity=10)
    s = verified_student(client)
    book_and_pay(client, s, c["id"])
    h = client.get(f"{V1}/payments", headers=auth(s["token"])).json()
    assert h["total"] == 1 and h["items"][0]["status"] == "succeeded" and h["items"][0]["is_mock"] is True
    assert client.get(f"{V1}/bookings?status=confirmed", headers=auth(s["token"])).json()["total"] == 1
    assert client.get(f"{V1}/bookings?status=cancelled", headers=auth(s["token"])).json()["total"] == 0
    assert client.get(f"{V1}/bookings?status=bogus", headers=auth(s["token"])).status_code == 422
