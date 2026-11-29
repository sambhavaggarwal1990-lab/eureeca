import datetime as dt
import itertools

from app.core.database import SessionLocal
from app.models import ReviewStatus, TeacherProfile, User

_n = itertools.count(1)
V1 = "/api/v1"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def future(days=3, hours=0):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days, hours=hours)).isoformat()


def register(client, *, email=None, role="student", college_email=True, **over):
    n = next(_n)
    email = email or (f"user{n}@iitm.ac.in" if college_email else f"user{n}@gmail.com")
    body = {"full_name": f"Test User {n}", "email": email, "password": "Passw0rd!x", "phone": "9876543210",
            "college": "IITM College of Engineering", "course": "B.Tech CSE", "academic_year": "2nd year",
            "preferred_languages": ["English", "Hindi"], "skills_to_learn": ["Python"], "skills_to_teach": [],
            "role": role}
    if role != "student":
        body["teacher_application"] = {"institution": "IITM", "designation": "Assistant Professor",
                                       "qualifications": "PhD CSE", "intended_skills": ["Python", "Design"]}
    body.update(over)
    r = client.post(f"{V1}/auth/register", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    return {"token": d["token"], "user": d["user"], "otp": d["verification"].get("dev_otp"), "email": email,
            "id": d["user"]["id"]}


def verified_student(client, **kw):
    u = register(client, **kw)
    r = client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    assert r.status_code == 200, r.text
    return u


def approve_teacher(client, admin_token, user):
    apps = client.get(f"{V1}/admin/teacher-applications", headers=auth(admin_token)).json()["items"]
    app = next(a for a in apps if a["user"]["id"] == user["id"])
    r = client.post(f"{V1}/admin/teacher-applications/{app['teacher_id']}/decision",
                    json={"decision": "approve"}, headers=auth(admin_token))
    assert r.status_code == 200, r.text
    return app["teacher_id"]


def approved_teacher(client, admin_token):
    u = verified_student(client, role="teacher")
    u["teacher_id"] = approve_teacher(client, admin_token, u)
    return u


def class_body(**over):
    body = {"title": "Python for beginners", "description": "Learn Python basics step by step with live projects.",
            "skill": "Python", "language": "English", "price": "100", "duration_minutes": 60, "capacity": 5,
            "sessions_count": 2, "first_session_at": future(3), "schedule_text": "Sat 6pm"}
    body.update(over)
    return body


def make_class(client, teacher, **over):
    r = client.post(f"{V1}/classes", json=class_body(**over), headers=auth(teacher["token"]))
    assert r.status_code == 201, r.text
    return r.json()


def book(client, student, class_id):
    return client.post(f"{V1}/bookings", json={"class_id": class_id}, headers=auth(student["token"]))


def pay(client, student, payment_id, outcome="success", event_id=None):
    body = {"outcome": outcome}
    if event_id:
        body["event_id"] = event_id
    return client.post(f"{V1}/payments/{payment_id}/mock/simulate", json=body, headers=auth(student["token"]))


def book_and_pay(client, student, class_id):
    r = book(client, student, class_id)
    assert r.status_code == 201, r.text
    b = r.json()
    r = pay(client, student, b["payment_id"])
    assert r.status_code == 200, r.text
    return r.json()
