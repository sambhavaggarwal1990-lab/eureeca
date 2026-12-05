"""Product limits (price / seats / sessions), description media, Google Meet links and the S3 storage backend."""
import io

import pytest

from app.core.config import Settings, settings
from app.services import storage
from tests.helpers import V1, approved_teacher, auth, class_body, future, make_class

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPG = b"\xff\xd8\xff\xe0" + b"0" * 64
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
MEET = "https://meet.google.com/abc-defg-hij"


def post_class(client, teacher, **over):
    return client.post(f"{V1}/classes", json=class_body(**over), headers=auth(teacher["token"]))


# ---- 1-3: price >= 59, seats 1..10, sessions 1..10 ---------------------------------------------------
@pytest.mark.parametrize("price,ok", [("58", False), ("58.99", False), ("59", True), ("199", True), ("200", False)])
def test_price_limits(client, admin_token, price, ok):
    t = approved_teacher(client, admin_token)
    assert (post_class(client, t, price=price).status_code == 201) is ok


@pytest.mark.parametrize("seats,ok", [(0, False), (1, True), (10, True), (11, False), (500, False)])
def test_seat_limits(client, admin_token, seats, ok):
    t = approved_teacher(client, admin_token)
    assert (post_class(client, t, capacity=seats).status_code == 201) is ok


def test_seats_are_required_no_unlimited_classes(client, admin_token):
    t = approved_teacher(client, admin_token)
    body = class_body()
    body.pop("capacity")
    assert client.post(f"{V1}/classes", json=body, headers=auth(t["token"])).status_code == 422
    body["capacity"] = None
    assert client.post(f"{V1}/classes", json=body, headers=auth(t["token"])).status_code == 422


@pytest.mark.parametrize("n,ok", [(0, False), (1, True), (10, True), (11, False)])
def test_session_count_limits(client, admin_token, n, ok):
    t = approved_teacher(client, admin_token)
    assert (post_class(client, t, sessions_count=n).status_code == 201) is ok


def test_session_times_list_is_capped_at_10(client, admin_token):
    t = approved_teacher(client, admin_token)
    times = [future(days=3 + i) for i in range(11)]
    body = class_body(session_times=times)
    body.pop("first_session_at")
    body.pop("sessions_count")
    assert client.post(f"{V1}/classes", json=body, headers=auth(t["token"])).status_code == 422


def test_cannot_add_an_eleventh_session(client, admin_token):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t, sessions_count=10)
    r = client.post(f"{V1}/classes/{c['id']}/schedules", json={"starts_at": future(days=99)}, headers=auth(t["token"]))
    assert r.status_code == 409


def test_edit_cannot_break_the_limits(client, admin_token):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t)
    url = f"{V1}/classes/{c['id']}"
    h = auth(t["token"])
    assert client.patch(url, json={"price": "58"}, headers=h).status_code == 422
    assert client.patch(url, json={"capacity": 11}, headers=h).status_code == 422
    assert client.patch(url, json={"capacity": None}, headers=h).status_code == 422  # would mean "unlimited"
    assert client.patch(url, json={"price": "59", "capacity": 10}, headers=h).status_code == 200


def test_public_config_exposes_the_limits(client):
    cfg = client.get(f"{V1}/config").json()
    assert (cfg["min_class_price"], cfg["max_capacity"], cfg["max_sessions"]) == (59, 10, 10)


def test_env_cannot_loosen_the_limits():
    with pytest.raises(ValueError):
        Settings(MIN_CLASS_PRICE_INR=29)
    with pytest.raises(ValueError):
        Settings(MAX_CLASS_CAPACITY=500)
    with pytest.raises(ValueError):
        Settings(MAX_CLASS_SESSIONS=12)


# ---- 4: media in the description -----------------------------------------------------------------------
def upload_media(client, teacher, class_id, data=PNG, name="poster.png"):
    return client.post(f"{V1}/classes/{class_id}/media", headers=auth(teacher["token"]),
                       files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def test_media_upload_display_and_remove(client, admin_token):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t)
    r = upload_media(client, t, c["id"])
    assert r.status_code == 201, r.text
    item = r.json()["media"][0]
    assert item["is_image"] and item["content_type"] == "image/png" and "key" not in item
    assert client.get(f"{V1}/classes/{c['id']}").json()["media"][0]["id"] == item["id"]  # shown on the public page
    assert item["url"] == f"{V1}/classes/{c['id']}/media/{item['id']}"
    f = client.get(item["url"])
    assert f.status_code == 200 and f.content == PNG and f.headers["content-type"] == "image/png"
    assert upload_media(client, t, c["id"], PDF, "syllabus.pdf").status_code == 201
    pdf_item = client.get(f"{V1}/classes/{c['id']}").json()["media"][1]
    assert pdf_item["is_image"] is False
    pdf = client.get(pdf_item["url"])
    assert pdf.content == PDF and pdf.headers["content-disposition"].startswith("attachment")
    gone = client.delete(f"{V1}/classes/{c['id']}/media/{item['id']}", headers=auth(t["token"]))
    assert gone.status_code == 200 and len(gone.json()["media"]) == 1
    assert client.get(f"{V1}/classes/{c['id']}/media/{item['id']}").status_code == 404


def test_media_rules(client, admin_token, monkeypatch):
    t, other = approved_teacher(client, admin_token), approved_teacher(client, admin_token)
    c = make_class(client, t)
    assert upload_media(client, other, c["id"]).status_code == 403  # not the owner
    assert client.post(f"{V1}/classes/{c['id']}/media", files={"file": ("a.png", io.BytesIO(PNG))}).status_code == 401
    assert upload_media(client, t, c["id"], b"GIF89a-not-allowed", "x.gif").status_code == 422  # magic bytes decide
    assert upload_media(client, t, c["id"], b"<html>x</html>", "x.png").status_code == 422
    assert upload_media(client, t, c["id"], b"", "empty.png").status_code == 422
    monkeypatch.setattr(settings, "CLASS_MEDIA_MAX_MB", 1)
    assert upload_media(client, t, c["id"], PNG + b"0" * (1024 * 1024)).status_code == 422  # over 1 MB
    monkeypatch.setattr(settings, "CLASS_MEDIA_MAX_MB", 3)
    monkeypatch.setattr(settings, "MAX_CLASS_MEDIA", 2)
    assert upload_media(client, t, c["id"], JPG, "a.jpg").status_code == 201
    assert upload_media(client, t, c["id"], PNG).status_code == 201
    assert upload_media(client, t, c["id"], PNG).status_code == 409  # limit reached, nothing stored
    assert client.get(f"{V1}/classes/{c['id']}/media/{'0' * 32}").status_code == 404
    assert client.get(f"{V1}/classes/{c['id']}/media/not-a-valid-id").status_code == 422


# ---- 5: Google Meet links --------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["https://meet.google.com/new", "https://meet.google.com/landing",
                                 "https://meet.google.com/abc-defg", "http://meet.google.com/abc-defg-hij",
                                 "https://meet.google.com.evil.example/abc-defg-hij"])
def test_incomplete_or_fake_meet_links_are_rejected(client, admin_token, url):
    t = approved_teacher(client, admin_token)
    r = post_class(client, t, meeting_url=url)
    assert r.status_code == 422 and "google meet" in r.json()["error"].lower()


def test_publishing_needs_a_real_meet_link(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "VIDEO_PROVIDER", "manual")
    t = approved_teacher(client, admin_token)
    r = post_class(client, t)
    assert r.status_code == 422 and "meet link" in r.json()["error"].lower()
    draft = post_class(client, t, publish=False)  # drafts may be saved without a link
    assert draft.status_code == 201 and draft.json()["status"] == "draft"
    assert all(s["meeting_url"] is None for s in draft.json()["schedules"])  # nothing fabricated
    cid = draft.json()["id"]
    assert client.post(f"{V1}/classes/{cid}/publish", headers=auth(t["token"])).status_code == 422
    r = client.patch(f"{V1}/classes/{cid}", json={"meeting_url": MEET}, headers=auth(t["token"]))
    assert r.status_code == 200 and r.json()["schedules"][0]["meeting_url"] == MEET
    assert client.post(f"{V1}/classes/{cid}/publish", headers=auth(t["token"])).status_code == 200
    # a published class can't lose its link
    r = client.patch(f"{V1}/classes/{cid}", json={"meeting_url": None}, headers=auth(t["token"]))
    assert r.status_code == 422
    r = client.patch(f"{V1}/classes/{cid}", json={"meeting_url": "https://meet.google.com/xyz-abcd-efg"}, headers=auth(t["token"]))
    assert r.status_code == 200 and all(s["meeting_url"].endswith("xyz-abcd-efg") for s in r.json()["schedules"])


def test_published_with_link_in_manual_mode(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "VIDEO_PROVIDER", "manual")
    t = approved_teacher(client, admin_token)
    c = make_class(client, t, meeting_url=MEET)
    assert c["status"] == "published" and {s["meeting_provider"] for s in c["schedules"]} == {"manual"}
    assert client.get(f"{V1}/config").json()["meeting_link_required"] is True


# ---- 7: S3-compatible storage (Supabase) -----------------------------------------------------------------
class FakeBody:
    def __init__(self, data):
        self.data = data

    def iter_chunks(self, size):
        for i in range(0, len(self.data), size):
            yield self.data[i:i + size]


class MissingKey(Exception):
    """Looks like botocore's ClientError for a missing object."""
    response = {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}


class FakeS3:
    """The few boto3 calls storage.py makes, backed by a dict."""

    def __init__(self):
        self.objects = {}
        self.calls = []

    def put_object(self, Bucket, Key, Body, ContentType):
        self.calls.append(("put", Bucket, Key))
        self.objects[(Bucket, Key)] = (Body, ContentType)

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise MissingKey()
        body, ctype = self.objects[(Bucket, Key)]
        return {"Body": FakeBody(body), "ContentLength": len(body), "ContentType": ctype}

    def delete_object(self, Bucket, Key):
        self.calls.append(("delete", Bucket, Key))
        self.objects.pop((Bucket, Key), None)

    def list_objects_v2(self, Bucket, MaxKeys):
        self.calls.append(("list", Bucket))
        return {"KeyCount": 0}


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    for k, v in {"STORAGE_BACKEND": "s3", "S3_BUCKET": "eurecaa-private",
                 "S3_ENDPOINT_URL": "https://x.storage.supabase.co/storage/v1/s3",
                 "S3_ACCESS_KEY_ID": "id", "S3_SECRET_ACCESS_KEY": "secret"}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(storage, "_client", lambda: fake)
    monkeypatch.setattr(storage, "_last_heartbeat", 0.0)
    return fake


def test_s3_backend_round_trip_for_media_avatar_and_documents(client, admin_token, s3, db):
    from sqlalchemy import select
    from app.models import VerificationDocument
    from tests.helpers import register
    t = approved_teacher(client, admin_token)
    c = make_class(client, t)
    item = upload_media(client, t, c["id"]).json()["media"][0]
    key = next(k for (_, k) in s3.objects if k.startswith(f"class-media/{c['id']}/"))
    assert s3.objects[("eurecaa-private", key)] == (PNG, "image/png")
    r = client.get(f"{V1}/classes/{c['id']}/media/{item['id']}")
    assert r.status_code == 200 and r.content == PNG and r.headers["content-length"] == str(len(PNG))
    # avatar
    r = client.post(f"{V1}/profiles/me/photo", headers=auth(t["token"]), files={"file": ("me.png", io.BytesIO(PNG))})
    assert r.status_code == 200
    assert client.get(f"{V1}/profiles/{t['id']}/photo").content == PNG
    # verification document: admin streams it, approval purges it from the bucket
    u = register(client, college_email=False)
    client.post(f"{V1}/auth/verify-email", json={"otp": u["otp"]}, headers=auth(u["token"]))
    r = client.post(f"{V1}/verification/documents", headers=auth(u["token"]), data={"doc_type": "fee_slip"},
                    files={"file": ("slip.pdf", io.BytesIO(PDF))})
    assert r.status_code == 201
    doc = db.scalar(select(VerificationDocument))
    assert ("eurecaa-private", doc.storage_key) in s3.objects
    r = client.get(f"{V1}/admin/verification/documents/{doc.id}/file", headers=auth(admin_token))
    assert r.status_code == 200 and r.content == PDF
    client.post(f"{V1}/admin/verification/documents/{doc.id}/decision", json={"decision": "approve"}, headers=auth(admin_token))
    assert ("eurecaa-private", doc.storage_key) not in s3.objects
    # removing media deletes the object
    client.delete(f"{V1}/classes/{c['id']}/media/{item['id']}", headers=auth(t["token"]))
    assert ("eurecaa-private", key) not in s3.objects


def test_s3_missing_object_is_a_404_not_a_500(client, admin_token, s3):
    t = approved_teacher(client, admin_token)
    c = make_class(client, t)
    item = upload_media(client, t, c["id"]).json()["media"][0]
    s3.objects.clear()
    assert client.get(f"{V1}/classes/{c['id']}/media/{item['id']}").status_code == 404


def test_s3_config_is_validated_and_heartbeat_is_throttled(s3, monkeypatch):
    assert storage.heartbeat() is True and storage.heartbeat() is False  # second call inside the interval
    assert [c[0] for c in s3.calls].count("list") == 1
    monkeypatch.setattr(settings, "S3_BUCKET", None)
    with pytest.raises(RuntimeError, match="S3_BUCKET"):
        settings.validate_storage()
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "dropbox")
    with pytest.raises(RuntimeError):
        settings.validate_storage()
