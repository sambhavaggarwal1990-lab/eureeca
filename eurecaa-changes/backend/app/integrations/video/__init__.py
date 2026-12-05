"""Video meeting provider abstraction.

Free-tier setup (the default, VIDEO_PROVIDER=manual): every teacher pastes the link of their
own Google Meet meeting. We validate it, store it and show it only to the class's teacher and
to confirmed students. Nothing is fabricated and no Google API, OAuth consent screen or
Workspace account is involved, so nothing can expire or hit a quota.

Why not create Meet links through the Google Calendar API? On a free Gmail account that needs
an OAuth refresh token, and Google expires those after 7 days while the consent screen is in
"Testing" status. It would also make one platform account the owner of every teacher's
meeting. The paste-a-link flow avoids both problems.

`VIDEO_PROVIDER=mock` returns a clearly fake, non-resolvable URL (`.invalid` TLD, reserved by
RFC 2606). It exists for local development and tests only.

To add an automatic provider, implement `create_meeting` and register it in `get_video_provider`.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings


@dataclass
class Meeting:
    provider: str
    url: str
    ref: str


class VideoProvider(Protocol):
    name: str

    def create_meeting(self, *, title: str, starts_at, duration_minutes: int) -> Meeting: ...


class MockVideoProvider:
    name = "mock"

    def create_meeting(self, *, title: str, starts_at, duration_minutes: int) -> Meeting:
        ref = secrets.token_hex(5)
        return Meeting(provider="mock", url=f"https://meet.mock.eurecaa.invalid/{ref}", ref=ref)


def get_video_provider() -> VideoProvider:
    if settings.VIDEO_PROVIDER.lower() == "mock":
        return MockVideoProvider()
    raise RuntimeError(f"Unknown VIDEO_PROVIDER '{settings.VIDEO_PROVIDER}'")


MEETING_URL_HELP = ("Use a full https link from Google Meet (like https://meet.google.com/abc-defg-hij), "
                    "Zoom, Microsoft Teams or Jitsi")

# Teacher-supplied links must come from known meeting hosts over HTTPS. Google Meet links must
# carry a real meeting code (abc-defg-hij) or a lookup nickname, so "meet.google.com/new" or
# "meet.google.com/landing" (pages, not meetings) are rejected.
_ALLOWED = re.compile(
    r"^https://(meet\.google\.com/(?:[a-z]{3}-[a-z]{4}-[a-z]{3}|lookup/[A-Za-z0-9_\-]+)(?:\?[A-Za-z0-9=&_%.\-]*)?|"
    r"[a-z0-9\-]+\.zoom\.us/j/[0-9A-Za-z?=&_.\-]+|"
    r"zoom\.us/j/[0-9A-Za-z?=&_.\-]+|teams\.microsoft\.com/[^\s]+|meet\.jit\.si/[A-Za-z0-9_\-]+)\Z")


def is_valid_meeting_url(url: str) -> bool:
    return bool(_ALLOWED.match(url))
