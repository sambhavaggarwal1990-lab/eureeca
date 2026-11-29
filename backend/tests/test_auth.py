import datetime as dt

import pytest
from sqlalchemy import select

from app.core.security import hash_otp, utcnow
from app.integrations import email as email_mod
from app.models import AuthSession, EmailOTP, User
from tests.helpers import V1, auth, register, verified_student


def test_register_college_email_and_verify(client):
    u = register(client)
    assert u["user"]["email_verified"] is False and u["user"]["can_book"] is False
    assert any("verification code" in m["subject"] for m in email_mod.OUTBOX)  # OTP email sent
    r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    assert r.status_code == 200
    assert r.json()["user"]["email_verified"] and r.json()["user"]["verification_status"] == "approved"
    assert r.json()["user"]["can_book"] is True


def test_non_college_email_needs_document_even_after_otp(client):
    u = register(client, college_email=False)
    r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    assert r.json()["user"]["email_verified"] is True
    assert r.json()["user"]["verification_status"] == "unverified"
    assert r.json()["user"]["can_book"] is False


def test_wrong_otp_rejected_and_attempts_limited(client):
    u = register(client)
    for _ in range(5):
        r = client.post(f"{V1}/auth/verify-email", json={"otp": "000000" if u["otp"] != "000000" else "111111"},
                        headers=auth(u["token"]))
        assert r.status_code == 422 and r.json()["code"] == "otp_invalid"
    r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    assert r.status_code == 429  # attempts exhausted even with the right code


def test_expired_otp(client, db):
    u = register(client)
    otp = db.scalar(select(EmailOTP))
    otp.expires_at = utcnow() - dt.timedelta(minutes=1)
    db.commit()
    r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    assert r.status_code == 422 and r.json()["code"] == "otp_expired"


def test_resend_otp_cooldown_and_old_code_invalidated(client):
    u = register(client)
    r = client.post(f"{V1}/auth/resend-otp", headers=auth(u["token"]))
    assert r.status_code == 429
    from app.core.config import settings
    settings.OTP_RESEND_COOLDOWN_SECONDS, old = 0, settings.OTP_RESEND_COOLDOWN_SECONDS
    try:
        r = client.post(f"{V1}/auth/resend-otp", headers=auth(u["token"]))
    finally:
        settings.OTP_RESEND_COOLDOWN_SECONDS = old
    assert r.status_code == 200
    new = r.json()["dev_otp"]
    if new != u["otp"]:
        r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
        assert r.status_code == 422
    r = client.post(f"{V1}/auth/verify-email", json={"otp": new}, headers=auth(u["token"]))
    assert r.status_code == 200


def test_duplicate_email_rejected_case_insensitive(client):
    u = register(client, email="dup@iitm.ac.in")
    r = client.post(f"{V1}/auth/register", json={
        "full_name": "Other", "email": "DUP@iitm.ac.in", "password": "Passw0rd!x", "phone": "9876543210",
        "college": "X", "course": "Y", "academic_year": "1"})
    assert r.status_code == 409 and r.json()["code"] == "email_taken"


@pytest.mark.parametrize("field,value", [
    ("password", "short1"), ("password", "allletters"), ("password", "12345678"), ("phone", "12345"),
    ("phone", "5876543210"), ("email", "not-an-email"), ("full_name", "x"), ("skills_to_learn", ["a", "b", "c", "d"]),
])
def test_register_validation(client, field, value):
    body = {"full_name": "Valid Name", "email": "v@iitm.ac.in", "password": "Passw0rd!x", "phone": "9876543210",
            "college": "X", "course": "Y", "academic_year": "1"}
    body[field] = value
    r = client.post(f"{V1}/auth/register", json=body)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"


def test_teacher_signup_requires_application(client):
    body = {"full_name": "Valid Name", "email": "t@iitm.ac.in", "password": "Passw0rd!x", "phone": "9876543210",
            "college": "X", "course": "Y", "academic_year": "1", "role": "teacher"}
    assert client.post(f"{V1}/auth/register", json=body).status_code == 422


def test_phone_normalised(client):
    u = register(client, phone="+91 98765-43210")
    assert u["user"]["phone"] == "9876543210"


def test_login_logout_and_token_revocation(client):
    u = verified_student(client, email="login@iitm.ac.in")
    r = client.post(f"{V1}/auth/login", json={"email": "LOGIN@iitm.ac.in", "password": "Passw0rd!x"})
    assert r.status_code == 200
    tok = r.json()["token"]
    assert client.get(f"{V1}/auth/me", headers=auth(tok)).status_code == 200
    assert client.post(f"{V1}/auth/logout", headers=auth(tok)).status_code == 200
    r = client.get(f"{V1}/auth/me", headers=auth(tok))
    assert r.status_code == 401 and r.json()["code"] == "session_ended"
    assert client.get(f"{V1}/auth/me", headers=auth(u["token"])).status_code == 200  # other session unaffected


def test_bad_credentials_generic_message(client):
    register(client, email="x@iitm.ac.in")
    a = client.post(f"{V1}/auth/login", json={"email": "x@iitm.ac.in", "password": "wrongpass1"})
    b = client.post(f"{V1}/auth/login", json={"email": "nobody@iitm.ac.in", "password": "wrongpass1"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"] == b.json()["error"]


def test_account_lockout_after_repeated_failures(client):
    register(client, email="lock@iitm.ac.in")
    for _ in range(5):
        client.post(f"{V1}/auth/login", json={"email": "lock@iitm.ac.in", "password": "bad-password1"})
    r = client.post(f"{V1}/auth/login", json={"email": "lock@iitm.ac.in", "password": "Passw0rd!x"})
    assert r.status_code == 429 and r.json()["code"] == "account_locked"


def test_idle_timeout_and_tampered_token(client, db):
    u = register(client)
    s = db.scalar(select(AuthSession))
    s.last_seen_at = utcnow() - dt.timedelta(minutes=120)
    db.commit()
    r = client.get(f"{V1}/auth/me", headers=auth(u["token"]))
    assert r.status_code == 401 and r.json()["code"] == "session_idle"
    r = client.get(f"{V1}/auth/me", headers=auth(u["token"][:-3] + "abc"))
    assert r.status_code == 401


def test_no_token_and_garbage_token(client):
    assert client.get(f"{V1}/auth/me").status_code == 401
    assert client.get(f"{V1}/auth/me", headers=auth("garbage")).status_code == 401


def test_password_is_hashed_with_argon2(client, db):
    register(client, email="h@iitm.ac.in")
    u = db.scalar(select(User).where(User.email == "h@iitm.ac.in"))
    assert u.password_hash.startswith("$argon2") and "Passw0rd" not in u.password_hash


def test_suspended_user_cannot_login_and_sessions_die(client, admin_token):
    u = verified_student(client)
    r = client.patch(f"{V1}/admin/users/{u['id']}/status", json={"status": "suspended", "reason": "abuse"},
                     headers=auth(admin_token))
    assert r.status_code == 200
    assert client.get(f"{V1}/auth/me", headers=auth(u["token"])).status_code == 401
    r = client.post(f"{V1}/auth/login", json={"email": u["email"], "password": "Passw0rd!x"})
    assert r.status_code == 403


def test_auth_rate_limit(client):
    from app.core.config import settings
    settings.RATE_LIMIT_ENABLED = True
    try:
        codes = [client.post(f"{V1}/auth/login", json={"email": "a@iitm.ac.in", "password": "x"}).status_code
                 for _ in range(settings.AUTH_RATE_LIMIT_PER_MINUTE + 3)]
    finally:
        settings.RATE_LIMIT_ENABLED = False
    assert codes.count(429) >= 3 and codes[0] == 401
