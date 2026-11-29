from __future__ import annotations

import re
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int


class Message(BaseModel):
    message: str


def clean_text(v: str) -> str:
    # collapse control characters / excess whitespace; output encoding is handled by React (no raw HTML)
    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
    return v.strip()


def _phone(v: str) -> str:
    digits = re.sub(r"[\s\-()]", "", v)
    digits = re.sub(r"^(\+91|91|0)(?=\d{10}$)", "", digits)
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        raise ValueError("Enter a valid 10-digit Indian mobile number")
    return digits


Phone = Annotated[str, AfterValidator(_phone)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120), AfterValidator(clean_text)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(clean_text)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000), AfterValidator(clean_text)]
Language = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)]
SkillName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80), AfterValidator(clean_text)]
def Txt(min_len: int, max_len: int):
    """Constrained, sanitised text type. (Field(min_length=..) on top of an Annotated str is silently ignored.)"""
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=min_len, max_length=max_len),
                     AfterValidator(clean_text)]


Password = Annotated[str, Field(min_length=8, max_length=128)]


def _dedupe_ci(values: list[str]) -> list[str]:
    seen, out = set(), []
    for v in values:
        k = v.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(v.strip())
    return out


def pagination(page: int, page_size: int, max_size: int = 100) -> tuple[int, int, int]:
    page = max(1, page)
    page_size = max(1, min(page_size, max_size))
    return page, page_size, (page - 1) * page_size


def make_page(items: list, total: int, page: int, page_size: int) -> dict:
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "pages": max(1, -(-total // page_size))}
