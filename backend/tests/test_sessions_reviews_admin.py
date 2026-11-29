import datetime as dt

from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import utcnow
from app.integrations import email as email_mod
from app.models import ClassSession, Notification, SessionStatus, Skill, UserSkill
from app.services import notifications, sessions as sess_svc
from app.tasks.jobs import run_once
from tests.helpers import (V1, approved_teacher, auth, book, book_and_pay, make_class, register, verified_student)


def enrolled(client, admin_token, **over):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t, meeting_url="https://meet.google.com/abc-defg-hij", **over)
    s = verified_student(client)
    book_and_pay(client, s, c["id"])
    sid = client.get(f"{V1}/classes/{c['id']}", headers=auth(t["token"])).json()["schedules"][0]["id"]
    return t, c, s, sid


def test_session_link_access_control(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    outsider = verified_student(client)
    other_teacher = approved_teacher(client, admin_token)
    assert client.get(f"{V1}/sessions/{sid}", headers=auth(s["token"])).json()["meeting_url"].startswith("https://meet.google.com")
    assert client.post(f"{V1}/sessions/{sid}/join", headers=auth(t["token"])).status_code == 200
    for u in (outsider, other_teacher):
        assert client.get(f"{V1}/sessions/{sid}", headers=auth(u["token"])).status_code == 404  # existence not revealed
        assert client.post(f"{V1}/sessions/{sid}/join", headers=auth(u["token"])).status_code == 404
    assert client.get(f"{V1}/sessions/{sid}").status_code == 401
    assert client.get(f"{V1}/sessions/{sid}", headers=auth(admin_token)).status_code == 200


def test_cancelled_enrollment_loses_session_access(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    bid = client.get(f"{V1}/bookings", headers=auth(s["token"])).json()["items"][0]["id"]
    client.post(f"{V1}/bookings/{bid}/cancel", headers=auth(s["token"]))
    assert client.get(f"{V1}/sessions/{sid}", headers=auth(s["token"])).status_code == 404


def test_upcoming_sessions_both_roles_one_account(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    # the teacher also enrols (as a student) in another teacher's class: one account, both views
    t2 = approved_teacher(client, admin_token)
    c2 = make_class(client, t2, title="Design sprint workshop", skill="Design")
    book_and_pay(client, t, c2["id"])
    roles = sorted({x["role"] for x in client.get(f"{V1}/sessions/upcoming", headers=auth(t["token"])).json()})
    assert roles == ["student", "teacher"]
    assert client.get(f"{V1}/dashboard/student", headers=auth(t["token"])).status_code == 200
    assert client.get(f"{V1}/dashboard/teacher", headers=auth(t["token"])).json()["is_teacher"] is True


def test_join_records_attendance_and_teacher_cancel_notifies(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    client.post(f"{V1}/sessions/{sid}/join", headers=auth(s["token"]))
    client.post(f"{V1}/sessions/{sid}/join", headers=auth(s["token"]))  # idempotent
    assert client.get(f"{V1}/dashboard/student", headers=auth(s["token"])).json()["learning_activity"]["sessions_attended"] == 1
    assert client.post(f"{V1}/sessions/{sid}/cancel", json={"reason": "Power cut"}, headers=auth(s["token"])).status_code == 403
    r = client.post(f"{V1}/sessions/{sid}/cancel", json={"reason": "Power cut"}, headers=auth(t["token"]))
    assert r.json()["status"] == "cancelled"
    assert client.post(f"{V1}/sessions/{sid}/join", headers=auth(s["token"])).status_code == 409
    assert any(n["type"] == "session_cancelled" for n in client.get(f"{V1}/notifications", headers=auth(s["token"])).json()["items"])


def test_reschedule_notifies_students(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    new = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=9)).isoformat()
    r = client.patch(f"{V1}/sessions/{sid}", json={"starts_at": new}, headers=auth(t["token"]))
    assert r.status_code == 200
    assert any(n["type"] == "session_rescheduled" for n in client.get(f"{V1}/notifications", headers=auth(s["token"])).json()["items"])
    past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).isoformat()
    assert client.patch(f"{V1}/sessions/{sid}", json={"starts_at": past}, headers=auth(t["token"])).status_code == 422


def test_reminders_are_deduplicated_and_emailed(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    sess = db.get(ClassSession, sid)
    sess.starts_at = utcnow() + dt.timedelta(minutes=50)
    sess.ends_at = sess.starts_at + dt.timedelta(hours=1)
    db.commit()
    first = sess_svc.send_reminders(db)
    assert first == 2  # student + teacher, tightest (1h) window only
    assert sess_svc.send_reminders(db) == 0  # running again creates nothing
    email_mod.OUTBOX.clear()
    assert notifications.dispatch_pending(db) >= 2
    assert any("Reminder" in m["subject"] for m in email_mod.OUTBOX)
    assert db.scalar(select(func.count()).select_from(Notification).where(Notification.type == "class_reminder")) == 2


def test_scheduler_tick_completes_sessions_and_class(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token, sessions_count=1)
    sess = db.get(ClassSession, sid)
    sess.starts_at, sess.ends_at = utcnow() - dt.timedelta(hours=3), utcnow() - dt.timedelta(hours=2)
    db.commit()
    out = run_once()
    assert out["sessions_completed"] == 1
    db.expire_all()
    assert db.get(ClassSession, sid).status == SessionStatus.COMPLETED
    assert client.get(f"{V1}/classes/{c['id']}", headers=auth(t["token"])).json()["status"] == "completed"
    assert all(n.email_status in ("sent", "skipped") for n in db.scalars(select(Notification)))


def test_notifications_listing_unread_mark_read(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    other = verified_student(client)
    n = client.get(f"{V1}/notifications", headers=auth(s["token"])).json()
    assert n["unread_count"] == len(n["items"]) >= 3
    assert client.get(f"{V1}/notifications/unread-count", headers=auth(s["token"])).json()["unread_count"] == n["unread_count"]
    nid = n["items"][0]["id"]
    assert client.post(f"{V1}/notifications/{nid}/read", headers=auth(other["token"])).status_code == 404  # not theirs
    r = client.post(f"{V1}/notifications/{nid}/read", headers=auth(s["token"])).json()
    assert r["unread_count"] == n["unread_count"] - 1
    assert client.post(f"{V1}/notifications/read-all", headers=auth(s["token"])).json()["unread_count"] == 0
    assert client.get(f"{V1}/notifications?unread_only=true", headers=auth(s["token"])).json()["total"] == 0


# ---- reviews -------------------------------------------------------------------
def finish(db, sid):
    sess = db.get(ClassSession, sid)
    sess.starts_at, sess.ends_at = utcnow() - dt.timedelta(hours=3), utcnow() - dt.timedelta(hours=2)
    db.commit()
    run_once()


def test_review_eligibility_rules(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    outsider = verified_student(client)
    body = {"class_id": c["id"], "rating": 5, "comment": "Great class, learned a lot!"}
    r = client.post(f"{V1}/reviews", json=body, headers=auth(s["token"]))
    assert r.status_code == 403  # nothing has taken place yet
    finish(db, sid)
    assert client.post(f"{V1}/reviews", json=body, headers=auth(outsider["token"])).status_code == 404  # never enrolled
    assert client.get(f"{V1}/reviews/eligible", headers=auth(s["token"])).json()[0]["class_id"] == c["id"]
    assert client.post(f"{V1}/reviews", json={**body, "rating": 6}, headers=auth(s["token"])).status_code == 422
    assert client.post(f"{V1}/reviews", json={**body, "comment": "ok"}, headers=auth(s["token"])).status_code == 422
    assert client.post(f"{V1}/reviews", json=body, headers=auth(s["token"])).status_code == 201
    r = client.post(f"{V1}/reviews", json=body, headers=auth(s["token"]))
    assert r.status_code == 409  # no duplicate reviews
    assert client.get(f"{V1}/reviews/eligible", headers=auth(s["token"])).json() == []
    pub = client.get(f"{V1}/classes/{c['id']}").json()
    assert pub["rating"] == 5.0 and pub["review_count"] == 1
    assert client.get(f"{V1}/classes/{c['id']}/reviews").json()["items"][0]["text"].startswith("Great")


def test_review_requires_attendance_when_configured(client, admin_token, db, monkeypatch):
    monkeypatch.setattr(settings, "REVIEW_REQUIRES_ATTENDANCE", True)
    t, c, s, sid = enrolled(client, admin_token)
    finish(db, sid)
    body = {"class_id": c["id"], "rating": 4, "comment": "Pretty good overall"}
    assert client.post(f"{V1}/reviews", json=body, headers=auth(s["token"])).status_code == 403
    sess = db.get(ClassSession, sid)
    from app.models import Enrollment, SessionAttendance
    db.add(SessionAttendance(session_id=sess.id, enrollment_id=db.scalar(select(Enrollment.id))))
    db.commit()
    assert client.post(f"{V1}/reviews", json=body, headers=auth(s["token"])).status_code == 201


# ---- dashboards + admin ----------------------------------------------------------
def test_student_and_teacher_dashboards_use_real_numbers(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    d = client.get(f"{V1}/dashboard/student", headers=auth(s["token"])).json()
    assert d["stats"]["upcoming_classes"] == 1 and d["stats"]["total_spent"] == 100.0
    assert d["payments"][0]["amount"] == 100.0 and d["verification"]["status"] == "approved"
    td = client.get(f"{V1}/dashboard/teacher", headers=auth(t["token"])).json()
    assert td["stats"]["students_enrolled"] == 1 and td["earnings"]["gross_sales"] == 100.0
    assert td["earnings"]["net_earned"] == 74.0 and td["earnings"]["balance_available"] == 74.0
    empty = verified_student(client)
    d0 = client.get(f"{V1}/dashboard/student", headers=auth(empty["token"])).json()
    assert d0["stats"]["total_bookings"] == 0 and d0["stats"]["total_spent"] == 0
    assert client.get(f"{V1}/dashboard/teacher", headers=auth(empty["token"])).json()["is_teacher"] is False


def test_payout_flow(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    bal = client.get(f"{V1}/admin/payouts/balances", headers=auth(admin_token)).json()
    assert bal[0]["unpaid"] == 74.0
    r = client.post(f"{V1}/admin/payouts", json={"teacher_id": t["teacher_id"]}, headers=auth(admin_token))
    assert r.status_code == 201 and r.json()["amount"] == 74.0
    pid = r.json()["id"]
    assert client.post(f"{V1}/admin/payouts", json={"teacher_id": t["teacher_id"]}, headers=auth(admin_token)).status_code == 409
    td = client.get(f"{V1}/dashboard/teacher", headers=auth(t["token"])).json()
    assert td["earnings"]["payout_in_progress"] == 74.0 and td["earnings"]["balance_available"] == 0
    # failing releases the money for a later payout
    assert client.post(f"{V1}/admin/payouts/{pid}/mark-failed", json={"reason": "bank rejected"}, headers=auth(admin_token)).status_code == 200
    r = client.post(f"{V1}/admin/payouts", json={"teacher_id": t["teacher_id"]}, headers=auth(admin_token))
    pid2 = r.json()["id"]
    assert client.post(f"{V1}/admin/payouts/{pid2}/mark-paid", json={"reference": "UTR123456"}, headers=auth(admin_token)).json()["status"] == "paid"
    assert client.post(f"{V1}/admin/payouts/{pid2}/mark-paid", json={"reference": "UTR1234"}, headers=auth(admin_token)).status_code == 409
    td = client.get(f"{V1}/dashboard/teacher", headers=auth(t["token"])).json()
    assert td["earnings"]["paid_out"] == 74.0 and td["payouts"][0]["reference"] == "UTR123456"
    assert any(n["type"] == "payout_update" for n in client.get(f"{V1}/notifications", headers=auth(t["token"])).json()["items"])
    # teachers cannot trigger payouts
    assert client.post(f"{V1}/admin/payouts", json={"teacher_id": t["teacher_id"]}, headers=auth(t["token"])).status_code == 403


def test_refund_reverses_teacher_balance_before_payout(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    bid = client.get(f"{V1}/bookings", headers=auth(s["token"])).json()["items"][0]["id"]
    client.post(f"{V1}/bookings/{bid}/cancel", headers=auth(s["token"]))
    assert client.get(f"{V1}/admin/payouts/balances", headers=auth(admin_token)).json() == []
    assert client.post(f"{V1}/admin/payouts", json={"teacher_id": t["teacher_id"]}, headers=auth(admin_token)).status_code == 409


def test_analytics_match_database(client, admin_token, db):
    t, c, s, sid = enrolled(client, admin_token)
    verified_student(client, skills_to_learn=["Python"])
    a = client.get(f"{V1}/admin/analytics", headers=auth(admin_token)).json()
    assert a["users"]["total"] == 3 and a["users"]["teachers"] == 1
    assert a["classes"]["total"] == 1 and a["enrollments"]["total"] == 1
    tx = a["transactions"]
    assert (tx["count"], tx["gross_volume"], tx["commission_collected"], tx["tax_allocation"]) == (1, 100.0, 23.0, 3.0)
    assert tx["teacher_earnings_accrued"] == 74.0 and tx["mock_payments_included"] is True
    assert a["most_requested_skills"][0] == {"skill": "Python", "requests": 3}
    assert a["pending"]["teacher_applications"] == 0


def test_admin_user_management_and_class_moderation(client, admin_token):
    t, c, s, sid = enrolled(client, admin_token)
    r = client.get(f"{V1}/admin/users?q={s['email']}", headers=auth(admin_token)).json()
    assert r["total"] == 1
    me_admin = client.get(f"{V1}/auth/me", headers=auth(admin_token)).json()
    assert client.patch(f"{V1}/admin/users/{me_admin['id']}/status", json={"status": "suspended", "reason": "x"},
                        headers=auth(admin_token)).status_code == 403  # can't lock yourself out
    assert client.patch(f"{V1}/admin/users/{s['id']}/status", json={"status": "suspended"}, headers=auth(admin_token)).status_code == 409
    client.patch(f"{V1}/admin/users/{s['id']}/status", json={"status": "suspended", "reason": "fraud"}, headers=auth(admin_token))
    client.patch(f"{V1}/admin/users/{s['id']}/status", json={"status": "active"}, headers=auth(admin_token))
    assert client.post(f"{V1}/auth/login", json={"email": s["email"], "password": "Passw0rd!x"}).status_code == 200
    r = client.patch(f"{V1}/admin/classes/{c['id']}", json={"title": "Moderated title"}, headers=auth(admin_token))
    assert r.json()["title"] == "Moderated title"
    r = client.post(f"{V1}/admin/classes/{c['id']}/cancel", json={"reason": "Policy violation"}, headers=auth(admin_token))
    assert r.json()["status"] == "cancelled"
    logs = client.get(f"{V1}/admin/logs", headers=auth(admin_token)).json()["items"]
    assert {"user.suspended", "user.active", "class.edit", "class.cancel"} <= {l["action"] for l in logs}


def test_admin_category_and_skill_management(client, admin_token):
    h = auth(admin_token)
    r = client.post(f"{V1}/admin/categories", json={"name": "Music"}, headers=h)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.post(f"{V1}/admin/categories", json={"name": "music"}, headers=h).status_code == 409
    r = client.post(f"{V1}/admin/skills", json={"name": "Guitar", "category_id": cid}, headers=h)
    assert r.status_code == 201
    assert "Guitar" in {s["name"] for c in client.get(f"{V1}/categories").json() for s in c["skills"]}
    assert client.delete(f"{V1}/admin/categories/{cid}", headers=h).status_code == 409  # still has skills
    client.patch(f"{V1}/admin/skills/{r.json()['id']}", json={"name": "Guitar", "category_id": cid, "is_active": False}, headers=h)
    assert "Guitar" not in {s["name"] for c in client.get(f"{V1}/categories").json() for s in c["skills"]}


def test_issue_reporting_and_resolution(client, admin_token):
    s = verified_student(client)
    assert client.post(f"{V1}/contact/report", json={"category": "payment", "subject": "x", "description": "short"}, headers=auth(s["token"])).status_code == 422
    r = client.post(f"{V1}/contact/report", json={"category": "payment", "subject": "Charged twice",
                    "description": "I was charged two times for one class."}, headers=auth(s["token"]))
    assert r.status_code == 201
    assert client.post(f"{V1}/contact/report", json={"category": "other", "subject": "abc", "description": "long enough text"}).status_code == 401
    iid = r.json()["id"]
    lst = client.get(f"{V1}/admin/issues?status=open", headers=auth(admin_token)).json()
    assert lst["total"] == 1 and lst["items"][0]["reporter"]["email"] == s["email"]
    r = client.patch(f"{V1}/admin/issues/{iid}", json={"status": "resolved", "resolution": "Refunded"}, headers=auth(admin_token))
    assert r.json()["status"] == "resolved"
    assert any(n["type"] == "issue_update" for n in client.get(f"{V1}/notifications", headers=auth(s["token"])).json()["items"])


def test_contact_and_interest_forms(client, admin_token):
    r = client.post(f"{V1}/contact", json={"name": "Ravi K", "email": "ravi@example.com", "message": "Do you support UPI?"})
    assert r.status_code == 201
    assert any(m["to"] == "ravi@example.com" for m in email_mod.OUTBOX)  # confirmation email
    assert client.post(f"{V1}/contact", json={"name": "R", "email": "bad", "message": "hi"}).status_code == 422
    r = client.post(f"{V1}/contact/interest", json={"name": "Asha", "email": "asha@example.com", "role_interest": "teach",
                                                    "skills": ["Python", "python"], "phone": "9876543210"})
    assert r.status_code == 201
    subs = client.get(f"{V1}/admin/contact-submissions", headers=auth(admin_token)).json()
    assert subs["total"] == 2
    assert client.get(f"{V1}/admin/contact-submissions?kind=interest", headers=auth(admin_token)).json()["items"][0]["skills"] == ["Python"]


def test_public_form_rate_limit(client):
    settings.RATE_LIMIT_ENABLED = True
    try:
        codes = [client.post(f"{V1}/contact", json={"name": "Ravi K", "email": "r@example.com", "message": "hello there friend"}).status_code
                 for _ in range(settings.PUBLIC_FORM_RATE_LIMIT_PER_MINUTE + 2)]
    finally:
        settings.RATE_LIMIT_ENABLED = False
    assert codes.count(429) == 2


def test_profile_update_photo_and_xss_text_is_stored_inert(client):
    import io
    s = verified_student(client)
    r = client.patch(f"{V1}/users/me", json={"bio": "I love <script>alert(1)</script> Python", "skills_to_learn": ["Python", "Excel"],
                                             "phone": "9123456780"}, headers=auth(s["token"]))
    assert r.status_code == 200 and r.json()["skills_to_learn"] == ["Python", "Excel"] and r.json()["phone"] == "9123456780"
    assert client.patch(f"{V1}/users/me", json={"skills_to_learn": ["a1", "b2", "c3", "d4"]}, headers=auth(s["token"])).status_code == 422
    assert client.patch(f"{V1}/users/me", json={"email": "evil@x.com", "is_admin": True}, headers=auth(s["token"])).json()["email"] == s["email"]
    assert client.get(f"{V1}/auth/me", headers=auth(s["token"])).json()["role"] == "student"  # mass-assignment ignored
    png = b"\x89PNG\r\n\x1a\n" + b"1" * 50
    r = client.post(f"{V1}/profiles/me/photo", files={"file": ("a.png", io.BytesIO(png), "image/png")}, headers=auth(s["token"]))
    assert r.status_code == 200 and r.json()["photo_url"]
    assert client.get(r.json()["photo_url"]).content == png
    assert client.post(f"{V1}/profiles/me/photo", files={"file": ("a.png", io.BytesIO(b"GIF89a-not-allowed"), "image/png")},
                       headers=auth(s["token"])).status_code == 422


def test_security_headers_cors_and_docs(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    r = client.options(f"{V1}/classes", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    r = client.options(f"{V1}/classes", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers
    assert client.get("/openapi.json").status_code == 200 and client.get("/docs").status_code == 200
