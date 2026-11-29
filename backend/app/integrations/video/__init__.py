"""Video meeting provider abstraction.

No real provider (Google Meet / Zoom / Jitsi) has been selected yet (SRS 2.5: "to be
finalised"). Two modes exist:

* teacher-supplied link ("manual"): the existing UI asks teachers for their own
  Google Meet link; we validate and store it. We never fabricate one.
* `mock` provider: returns a clearly fake, non-resolvable URL (`.invalid` TLD,
  reserved by RFC 2606) so the flow can be exercised without pretending a real
  meeting exists.

To add a provider, implement `create_meeting` and register it in `get_video_provider`.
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


# Teacher-supplied links must come from known meeting hosts over HTTPS.
_ALLOWED = re.compile(
    r"^https://(meet\.google\.com/[A-Za-z0-9\-?=&_]+|[a-z0-9\-]+\.zoom\.us/j/[0-9A-Za-z?=&_.\-]+|"
    r"zoom\.us/j/[0-9A-Za-z?=&_.\-]+|teams\.microsoft\.com/[^\s]+|meet\.jit\.si/[A-Za-z0-9_\-]+)$")


def is_valid_meeting_url(url: str) -> bool:
    return bool(_ALLOWED.match(url))
