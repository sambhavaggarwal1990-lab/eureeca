import datetime as dt

import pytest

from tests.helpers import (V1, approved_teacher, auth, book, book_and_pay, class_body, future, make_class, register,
                           verified_student)


def test_create_publish_discover(client, admin_token):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t, title="Python for beginners")
    assert c["status"] == "published" and len(c["schedules"]) == 2  # weekly sessions generated
    assert c["schedules"][0]["meeting_provider"] == "mock" and c["schedules"][0]["is_placeholder_link"] is True
    assert ".invalid" in c["schedules"][0]["meeting_url"]  # clearly fake, never a real meeting link
    r = client.get(f"{V1}/classes").json()
    assert r["total"] == 1 and r["items"][0]["teacher"] == t["user"]["name"]
    assert "meeting_url" not in r["items"][0]  # private fields never in public listing


def test_search_filters_sort_pagination(client, admin_token):
    t = approved_teacher(client, admin_token)
    make_class(client, t, title="Python basics class", price="60", language="English", skill="Python")
    make_class(client, t, title="Figma design sprint", price="150", language="Hindi", skill="Design",
               description="Design thinking with Figma, in Hindi language.")
    make_class(client, t, title="Git and GitHub workflow", price="99", language="Hinglish", skill="Git & GitHub")
    g = lambda **q: client.get(f"{V1}/classes", params=q).json()
    assert g(skill="Design")["total"] == 1
    assert g(language="hindi")["total"] == 1
    assert g(q="figma")["items"][0]["title"].startswith("Figma")
    assert g(teacher=t["user"]["name"][:6])["total"] == 3
    assert g(teacher="nobody")["total"] == 0
    assert [i["price"] for i in g(sort="price_asc")["items"]] == [60.0, 99.0, 150.0]
    assert g(min_price=70, max_price=120)["total"] == 1
    p = g(page=2, page_size=2)
    assert p["total"] == 3 and len(p["items"]) == 1 and p["pages"] == 2
    assert g(sort="bogus") if False else client.get(f"{V1}/classes?sort=bogus").status_code == 422
    assert client.get(f"{V1}/classes?page_size=1000").status_code == 422


def test_search_is_sql_injection_safe(client, admin_token):
    t = approved_teacher(client, admin_token)
    make_class(client, t)
    r = client.get(f"{V1}/classes", params={"q": "'; DROP TABLE classes; --"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get(f"{V1}/classes").json()["total"] == 1


@pytest.mark.parametrize("over,msg", [
    ({"price": "10"}, "Price"), ({"price": "58.99"}, "Price"), ({"price": "5000"}, "Price"), ({"price": "abc"}, "price"),
    ({"title": "abc"}, "title"), ({"description": "short"}, "description"), ({"capacity": 0}, "capacity"),
    ({"capacity": 11}, "capacity"), ({"sessions_count": 11}, "sessions"), ({"sessions_count": 0}, "sessions"),
    ({"sessions_count": 99}, "sessions"), ({"duration_minutes": 5}, "duration"),
    ({"first_session_at": "2020-01-01T10:00:00+05:30"}, "future"), ({"first_session_at": "2030-01-01T10:00:00"}, "timezone"),
    ({"meeting_url": "http://meet.google.com/abc"}, "https"), ({"meeting_url": "https://evil.example/abc"}, "Google Meet"),
    ({"first_session_at": None}, "first session"),
])
def test_class_validation(client, admin_token, over, msg):
    t = approved_teacher(client, admin_token)
    body = class_body(**over)
    if over.get("first_session_at", 1) is None:
        body.pop("first_session_at")
    r = client.post(f"{V1}/classes", json=body, headers=auth(t["token"]))
    assert r.status_code == 422, r.text
    assert msg.lower() in r.json()["error"].lower()


def test_unapproved_and_anonymous_cannot_create(client):
    s = verified_student(client)
    assert client.post(f"{V1}/classes", json=class_body(), headers=auth(s["token"])).status_code == 403
    assert client.post(f"{V1}/classes", json=class_body()).status_code == 401


def test_only_owner_can_edit_publish_cancel(client, admin_token):
    a, b = approved_teacher(client, admin_token), approved_teacher(client, admin_token)
    c = make_class(client, a)
    for method, path, body in [("patch", "", {"title": "Hijacked title"}), ("post", "/unpublish", None),
                               ("post", "/cancel", {"reason": "because"}), ("get", "/students", None)]:
        r = getattr(client, method)(f"{V1}/classes/{c['id']}{path}", headers=auth(b["token"]), **({"json": body} if body else {}))
        assert r.status_code == 403, (method, path)


def test_unpublish_hides_class_and_blocks_booking(client, admin_token):
    t = approved_teacher(client, admin_token)
    s = verified_student(client)
    c = make_class(client, t)
    assert client.post(f"{V1}/classes/{c['id']}/unpublish", headers=auth(t["token"])).json()["status"] == "unpublished"
    assert client.get(f"{V1}/classes").json()["total"] == 0
    assert client.get(f"{V1}/classes/{c['id']}").status_code == 404  # anonymous can't see it
    assert client.get(f"{V1}/classes/{c['id']}", headers=auth(t["token"])).status_code == 200  # owner can
    r = book(client, s, c["id"])
    assert r.status_code == 409 and r.json()["code"] == "class_unavailable"
    assert client.post(f"{V1}/classes/{c['id']}/publish", headers=auth(t["token"])).json()["status"] == "published"
    assert book(client, s, c["id"]).status_code == 201


def test_draft_class_not_bookable_until_published(client, admin_token):
    t = approved_teacher(client, admin_token)
    s = verified_student(client)
    c = make_class(client, t, publish=False)
    assert c["status"] == "draft"
    assert book(client, s, c["id"]).status_code == 409
    assert client.get(f"{V1}/classes").json()["total"] == 0


def test_meeting_link_only_for_owner_or_confirmed_students(client, admin_token):
    t = approved_teacher(client, admin_token)
    s, other = verified_student(client), verified_student(client)
    c = make_class(client, t, meeting_url="https://meet.google.com/abc-defg-hij")
    pub = client.get(f"{V1}/classes/{c['id']}").json()
    assert pub["schedules"][0]["meeting_url"] is None and "meeting_url" not in pub
    book_and_pay(client, s, c["id"])
    mine = client.get(f"{V1}/classes/{c['id']}", headers=auth(s["token"])).json()
    assert mine["schedules"][0]["meeting_url"] == "https://meet.google.com/abc-defg-hij"
    oth = client.get(f"{V1}/classes/{c['id']}", headers=auth(other["token"])).json()
    assert oth["schedules"][0]["meeting_url"] is None
    own = client.get(f"{V1}/classes/{c['id']}", headers=auth(t["token"])).json()
    assert own["meeting_url"] and own["viewer"]["is_owner"]


def test_edit_rules_after_enrollment(client, admin_token):
    t = approved_teacher(client, admin_token)
    s = verified_student(client)
    c = make_class(client, t, capacity=3)
    assert client.patch(f"{V1}/classes/{c['id']}", json={"title": "A better title"}, headers=auth(t["token"])).json()["title"] == "A better title"
    book_and_pay(client, s, c["id"])
    r = client.patch(f"{V1}/classes/{c['id']}", json={"price": "120"}, headers=auth(t["token"]))
    assert r.status_code == 409
    r = client.patch(f"{V1}/classes/{c['id']}", json={"capacity": 1}, headers=auth(t["token"]))
    assert r.status_code == 200
    s2 = verified_student(client)
    assert book(client, s2, c["id"]).status_code == 409  # now full


def test_add_schedule_and_teacher_students_list(client, admin_token):
    t = approved_teacher(client, admin_token)
    s = verified_student(client)
    c = make_class(client, t, sessions_count=1)
    when = future(10)
    r = client.post(f"{V1}/classes/{c['id']}/schedules", json={"starts_at": when}, headers=auth(t["token"]))
    assert r.status_code == 201 and len(r.json()["schedules"]) == 2
    assert client.post(f"{V1}/classes/{c['id']}/schedules", json={"starts_at": when}, headers=auth(t["token"])).status_code == 409
    book_and_pay(client, s, c["id"])
    st = client.get(f"{V1}/classes/{c['id']}/students", headers=auth(t["token"])).json()
    assert [x["student_id"] for x in st] == [s["id"]]
    ten = client.get(f"{V1}/enrollments/teaching", headers=auth(t["token"])).json()
    assert ten["total"] == 1


def test_categories_and_config_public(client):
    cats = client.get(f"{V1}/categories").json()
    names = {s["name"] for c in cats for s in c["skills"]}
    assert {"Python", "Generative AI", "Web development", "Design", "Career", "Other"} <= names
    cfg = client.get(f"{V1}/config").json()
    assert cfg["payments_are_mock"] is True and cfg["min_class_price"] == 59


def test_public_profiles_hide_private_data(client, admin_token):
    t = approved_teacher(client, admin_token)
    make_class(client, t)
    p = client.get(f"{V1}/teachers/{t['teacher_id']}").json()
    assert p["name"] == t["user"]["name"] and len(p["classes"]) == 1
    blob = str(p)
    assert t["email"] not in blob and "9876543210" not in blob
    pr = client.get(f"{V1}/profiles/{t['id']}").json()
    assert "email" not in pr and "phone" not in pr
