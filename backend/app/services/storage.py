"""Private file storage for verification documents and avatars.

Files live under UPLOAD_DIR, which is never mounted as static content. The only
way to read a verification document is an authenticated *admin* endpoint that
streams it. Stored names are random, so nothing user-controlled reaches the
filesystem path. Content type is decided by magic bytes, never by the
client-supplied header or extension.

Production note: Render's disk is ephemeral unless a Persistent Disk is attached
at UPLOAD_DIR (see render.yaml). Swap this module for S3/GCS if you prefer.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.errors import Unprocessable

DOC_TYPES = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}
PHOTO_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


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


def _root() -> Path:
    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _clean_name(name: str | None) -> str:
    name = os.path.basename(name or "upload")
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120] or "upload"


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
    path = _root() / key
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return StoredFile(key=key, content_type=ctype, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                      filename=_clean_name(upload.filename))


def resolve(key: str) -> Path:
    root = _root().resolve()
    path = (root / key).resolve()
    if root not in path.parents:  # defence in depth against traversal
        raise Unprocessable("Invalid file reference")
    return path


def delete(key: str | None) -> bool:
    if not key:
        return False
    try:
        resolve(key).unlink(missing_ok=True)
        return True
    except OSError:
        return False
