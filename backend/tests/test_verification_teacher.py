import io
import os

from sqlalchemy import select

from app.core.config import settings
from app.models import AdminLog, VerificationDocument
from tests.helpers import (V1, approve_teacher, approved_teacher, auth, class_body, make_class, register,
                           verified_student)

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def upload(client, user, data=PDF, name="slip.pdf", doc_type="fee_slip", **extra):
    return client.post(f"{V1}/verification/documents", headers=auth(user["token"]),
                       data={"doc_type": doc_type, **extra}, files={"file": (name, io.BytesIO(data), "application/pdf")})


def test_document_flow_approve_purges_file(client, admin_token, db):
    u = register(client, college_email=False)
    client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    r = upload(client, u)
    assert r.status_code == 201 and "storage_key" not in r.json()
    me = client.get(f"{V1}/auth/me", headers=auth(u["token"])).json()
    assert me["verification_status"] == "pending" and me["can_book"] is False
    doc = db.scalar(select(VerificationDocument))
    path = os.path.join(settings.UPLOAD_DIR, doc.storage_key)
    assert os.path.exists(path) and oct(os.stat(path).st_mode)[-3:] == "600"
    # admin can view it (audited)
    r = client.get(f"{V1}/admin/verification/documents/{doc.id}/file", headers=auth(admin_token))
    assert r.status_code == 200 and r.content == PDF and r.headers["cache-control"] == "no-store"
    r = client.post(f"{V1}/admin/verification/documents/{doc.id}/decision", json={"decision": "approve"},
                    headers=auth(admin_token))
    assert r.status_code == 200 and r.json()["file_deleted"] is True
    assert not os.path.exists(path)  # retention policy
    me = client.get(f"{V1}/auth/me", headers=auth(u["token"])).json()
    assert me["verification_status"] == "approved" and me["can_book"] is True
    actions = [l.action for l in db.scalars(select(AdminLog))]
    assert "document.view" in actions and "document.approve" in actions
    r = client.get(f"{V1}/admin/verification/documents/{doc.id}/file", headers=auth(admin_token))
    assert r.status_code == 409  # purged


def test_document_reject_needs_reason_and_user_can_resubmit(client, admin_token, db):
    u = register(client, college_email=False)
    upload(client, u)
    doc = db.scalar(select(VerificationDocument))
    url = f"{V1}/admin/verification/documents/{doc.id}/decision"
    assert client.post(url, json={"decision": "reject"}, headers=auth(admin_token)).status_code == 409
    r = client.post(url, json={"decision": "reject", "reason": "Blurry"}, headers=auth(admin_token))
    assert r.status_code == 200
    me = client.get(f"{V1}/auth/me", headers=auth(u["token"])).json()
    assert me["verification_status"] == "rejected" and me["verification_reason"] == "Blurry"
    assert upload(client, u, PNG, "id.png", "id_card").status_code == 201
    assert client.post(url, json={"decision": "approve"}, headers=auth(admin_token)).status_code == 409  # already decided


def test_upload_rejects_wrong_type_spoofed_and_oversize(client):
    u = register(client)
    assert upload(client, u, b"MZ\x90\x00 not a pdf", "evil.pdf").status_code == 422  # magic bytes, not extension
    assert upload(client, u, b"<html><script>alert(1)</script>", "x.png").status_code == 422
    assert upload(client, u, b"", "empty.pdf").status_code == 422
    big = PDF + b"0" * (settings.MAX_UPLOAD_MB * 1024 * 1024)
    assert upload(client, u, big).status_code == 422


def test_documents_never_reachable_by_non_admin_or_anonymous(client, admin_token, db):
    u = register(client)
    other = register(client)
    upload(client, u)
    doc = db.scalar(select(VerificationDocument))
    url = f"{V1}/admin/verification/documents/{doc.id}/file"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth(u["token"])).status_code == 403  # even the owner: admin-only
    assert client.get(url, headers=auth(other["token"])).status_code == 403
    assert client.get(f"{V1}/admin/verification/documents", headers=auth(other["token"])).status_code == 403
    # stored key / path never leaks through user-facing metadata
    listing = client.get(f"{V1}/verification/documents", headers=auth(u["token"])).json()
    assert "storage_key" not in listing[0] and "url" not in listing[0]
    assert client.get("/storage/anything").status_code == 404


def test_teacher_application_lifecycle(client, admin_token):
    u = verified_student(client)
    assert client.get(f"{V1}/teachers/application", headers=auth(u["token"])).json()["status"] == "none"
    body = {"institution": "IITM", "designation": "Lecturer", "qualifications": "MTech", "intended_skills": ["Python"]}
    r = client.post(f"{V1}/teachers/apply", json=body, headers=auth(u["token"]))
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert client.post(f"{V1}/teachers/apply", json=body, headers=auth(u["token"])).status_code == 409  # already pending
    # pending teacher can't publish
    r = client.post(f"{V1}/classes", json=class_body(), headers=auth(u["token"]))
    assert r.status_code == 403 and r.json()["code"] == "teacher_not_approved"
    app_id = client.get(f"{V1}/teachers/application", headers=auth(u["token"])).json()["id"]
    url = f"{V1}/admin/teacher-applications/{app_id}/decision"
    assert client.post(url, json={"decision": "reject"}, headers=auth(admin_token)).status_code == 409  # reason required
    r = client.post(url, json={"decision": "reject", "reason": "Need credentials"}, headers=auth(admin_token))
    assert r.status_code == 200
    me = client.get(f"{V1}/auth/me", headers=auth(u["token"])).json()
    assert me["teach_status"] == "rejected" and me["role"] == "student"
    assert client.post(f"{V1}/classes", json=class_body(), headers=auth(u["token"])).status_code == 403
    # re-apply, then approve
    assert client.post(f"{V1}/teachers/apply", json=body, headers=auth(u["token"])).status_code == 201
    approve_teacher(client, admin_token, u)
    me = client.get(f"{V1}/auth/me", headers=auth(u["token"])).json()
    assert me["teach_status"] == "approved" and me["role"] == "both" and set(me["roles"]) == {"student", "teacher"}
    assert make_class(client, u)["status"] == "published"  # one account, both roles


def test_unverified_email_cannot_apply(client):
    u = register(client)
    r = client.post(f"{V1}/teachers/apply", headers=auth(u["token"]),
                    json={"institution": "I", "designation": "D", "intended_skills": ["Python"]})
    assert r.status_code == 403


def test_signup_as_teacher_creates_pending_application_and_notifies(client, admin_token):
    u = register(client, role="both")
    assert u["user"]["teach_status"] == "pending"
    n = client.get(f"{V1}/notifications", headers=auth(u["token"])).json()
    assert any(x["type"] == "teacher_application_submitted" for x in n["items"])
    apps = client.get(f"{V1}/admin/teacher-applications", headers=auth(admin_token)).json()
    assert apps["total"] == 1


def test_admin_decisions_are_audit_logged(client, admin_token):
    u = verified_student(client, role="teacher")
    approve_teacher(client, admin_token, u)
    logs = client.get(f"{V1}/admin/logs?action=teacher_application", headers=auth(admin_token)).json()
    assert logs["items"][0]["action"] == "teacher_application.approve" and logs["items"][0]["ip_address"]


def test_admin_endpoints_forbidden_for_regular_users(client):
    u = verified_student(client)
    for path in ("analytics", "users", "payments", "transactions", "commission", "payouts", "issues", "logs",
                 "categories", "teacher-applications", "classes", "contact-submissions"):
        assert client.get(f"{V1}/admin/{path}", headers=auth(u["token"])).status_code == 403, path
        assert client.get(f"{V1}/admin/{path}").status_code == 401, path
