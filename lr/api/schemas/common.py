"""
=========================================================
Learning Report Automation

Module:
    common.py (schemas)

Purpose:
    Shared response envelope for every paginated list
    endpoint, so callers always get the same shape back
    regardless of which resource they're listing.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from typing import Generic, TypeVar

from pydantic import BaseModel

ItemType = TypeVar("ItemType")


class Page(BaseModel, Generic[ItemType]):

    items: list[ItemType]
    total: int
    page: int
    page_size: int
    total_pages: int

    @classmethod
    def build(cls, items: list, total: int, page: int, page_size: int) -> "Page":

        total_pages = (total + page_size - 1) // page_size if page_size else 0

        return cls(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=max(total_pages, 1 if total else 0)
        )
