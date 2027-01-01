"""Read-only course section metadata. No roster, SIS identifiers or enrollment data."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .client import fetch_all_paginated_results


def _positive(raw: object) -> int:
    if not re.fullmatch("[1-9][0-9]{0,18}", str(raw)):
        raise ValueError("SECTION_ID_INVALID")
    return int(str(raw))


async def snapshot(course_id: str | int) -> dict[str, Any]:
    cid = _positive(course_id)
    response = await fetch_all_paginated_results(
        f"/courses/{cid}/sections", {"include[]": ["total_students"]}
    )
    if not isinstance(response, list):
        raise ValueError("SECTIONS_UNAVAILABLE")
    records: list[dict[str, Any]] = []
    for row in response:
        if not isinstance(row, dict) or _positive(row.get("course_id")) != cid:
            raise ValueError("SECTION_COURSE_MISMATCH")
        name = row.get("name")
        if not isinstance(name, str):
            raise ValueError("SECTION_NAME_MISSING")
        origin = row.get("nonxlist_course_id")
        total = row.get("total_students")
        records.append(
            {
                "id": _positive(row.get("id")),
                "name": name,
                "original_course": _positive(origin) if origin is not None else None,
                "created": row.get("created_at"),
                "total_students": total if type(total) is int and total >= 0 else None,
                "sis_linked": bool(row["sis_section_id"])
                if "sis_section_id" in row
                else None,
            }
        )
    records.sort(key=lambda r: r["id"])
    ids = Counter(r["id"] for r in records)
    names = Counter(r["name"].strip().casefold() for r in records)
    return {
        "course_id": cid,
        "sections": records,
        "repeated_ids": sorted(i for i, count in ids.items() if count > 1),
        "repeated_names": sorted(k for k, count in names.items() if count > 1),
    }
