"""File storage for verification documents, avatars and class media.

Two interchangeable backends, chosen with STORAGE_BACKEND:

* ``local`` (default): files live under UPLOAD_DIR. On Render's free plan that disk is
  ephemeral, so files vanish on every restart or deploy. Fine for development only.
* ``s3``: any S3-compatible bucket. Built for Supabase Storage (free plan, no credit card):
  S3_ENDPOINT_URL=https://<project-ref>.storage.supabase.co/storage/v1/s3

Either way the storage is PRIVATE: nothing is served from a public bucket or static mount.
Every read goes through an API endpoint that streams the file, so the access rules
(admin-only for verification documents, public for avatars / class media) stay in the API.
Stored names are random, so nothing user-controlled reaches a path or an object key.
Content type is decided by magic bytes, never by the client-supplied header or extension.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fastapi import UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import NotFound, Unprocessable

log = logging.getLogger("eurecaa.storage")

DOC_TYPES = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}
PHOTO_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
MEDIA_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "application/pdf": "pdf"}


@dataclass
class StoredFile:
    key: str
    content_type: str
    size: int
    sha256: str
    filename: str


def sniff_content_type(head: bytes) -> str | None:
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def uses_s3() -> bool:
    return settings.STORAGE_BACKEND.lower() == "s3"


# ---- S3 client (lazy: the local backend never imports boto3) ------------------------------------
@lru_cache(maxsize=1)
def _client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3", endpoint_url=settings.S3_ENDPOINT_URL, region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY_ID, aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
        # Supabase needs path-style addressing (https://<endpoint>/<bucket>/<key>)
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=30))


def _is_missing(exc: Exception) -> bool:
    resp = getattr(exc, "response", None) or {}
    code = str(resp.get("Error", {}).get("Code", ""))
    status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("NoSuchKey", "404", "NotFound") or status == 404


# ---- local backend helpers ------------------------------------------------------------------------
def _root() -> Path:
    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def resolve(key: str) -> Path:
    """Local backend only: map a storage key to a path, refusing anything outside UPLOAD_DIR."""
    root = _root().resolve()
    path = (root / key).resolve()
    if root not in path.parents:  # defence in depth against traversal
        raise Unprocessable("Invalid file reference")
    return path


def _clean_name(name: str | None) -> str:
    name = os.path.basename(name or "upload")
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120] or "upload"


def _write(key: str, data: bytes, content_type: str) -> None:
    if uses_s3():
        _client().put_object(Bucket=settings.S3_BUCKET, Key=key, Body=data, ContentType=content_type)
        return
    path = resolve(key)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


# ---- public API -----------------------------------------------------------------------------------
async def save_upload(upload: UploadFile, *, subdir: str, allowed: dict[str, str], max_mb: int | None = None) -> StoredFile:
    max_bytes = (max_mb or settings.MAX_UPLOAD_MB) * 1024 * 1024
    data = bytearray()
    while chunk := await upload.read(64 * 1024):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise Unprocessable(f"File is too large (max {max_mb or settings.MAX_UPLOAD_MB} MB)")
    if not data:
        raise Unprocessable("The uploaded file is empty")
    ctype = sniff_content_type(bytes(data[:16]))
    if ctype not in allowed:
        raise Unprocessable("Unsupported file type. Allowed: " + ", ".join(sorted(set(allowed.values()))).upper())
    key = f"{subdir}/{uuid.uuid4().hex}.{allowed[ctype]}"
    # blocking disk / network I/O must not stall the event loop
    await run_in_threadpool(_write, key, bytes(data), ctype)
    return StoredFile(key=key, content_type=ctype, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                      filename=_clean_name(upload.filename))


def file_response(key: str, *, media_type: str, filename: str | None = None, headers: dict | None = None,
                  download: bool = False) -> Response:
    """Stream a stored file. Raises NotFound when the file is gone."""
    headers = dict(headers or {})
    disposition = "attachment" if download else "inline"
    if uses_s3():
        try:
            obj = _client().get_object(Bucket=settings.S3_BUCKET, Key=key)
        except Exception as exc:  # botocore.exceptions.ClientError and friends
            if _is_missing(exc):
                raise NotFound("The stored file is missing") from exc
            log.exception("storage read failed for %s", key)
            raise
        if filename:
            headers["Content-Disposition"] = f'{disposition}; filename="{_clean_name(filename)}"'
        if obj.get("ContentLength") is not None:
            headers["Content-Length"] = str(obj["ContentLength"])
        return StreamingResponse(obj["Body"].iter_chunks(64 * 1024), media_type=media_type, headers=headers)
    path = resolve(key)
    if not path.exists():
        raise NotFound("The stored file is missing")
    return FileResponse(path, media_type=media_type, filename=filename, headers=headers,
                        content_disposition_type=disposition)


def delete(key: str | None) -> bool:
    if not key:
        return False
    try:
        if uses_s3():
            _client().delete_object(Bucket=settings.S3_BUCKET, Key=key)
        else:
            resolve(key).unlink(missing_ok=True)
        return True
    except Exception:  # noqa: BLE001 - deleting is best-effort and must never break a request
        log.warning("could not delete stored file %s", key, exc_info=True)
        return False


_last_heartbeat = 0.0


def heartbeat(min_interval_seconds: int = 12 * 3600) -> bool:
    """Touch the bucket at most once per interval.

    Supabase pauses Free-plan projects that see no activity for about a week. A cheap list call
    from the scheduler keeps the storage project from going quiet while the app is awake.
    Returns True when a request was actually sent."""
    global _last_heartbeat
    if not uses_s3():
        return False
    now = time.monotonic()
    if _last_heartbeat and now - _last_heartbeat < min_interval_seconds:
        return False
    _last_heartbeat = now
    try:
        _client().list_objects_v2(Bucket=settings.S3_BUCKET, MaxKeys=1)
        return True
    except Exception:  # noqa: BLE001
        log.warning("storage heartbeat failed", exc_info=True)
        _last_heartbeat = now - min_interval_seconds + 600  # retry in ~10 minutes
        return False
