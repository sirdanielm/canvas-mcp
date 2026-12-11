"""Independent readback for the JSON-only exact score profile."""

from __future__ import annotations

import asyncio
from typing import Any

from .client import GradebookClient, GradebookError
from .model import digest, identifier, submission_cell


async def columns(
    client: GradebookClient, course_id: str, assignments: set[str]
) -> dict[str, dict[str, Any]]:
    """Positively bind every visible submission in every affected assignment."""
    result: dict[str, dict[str, Any]] = {}
    async with asyncio.timeout(90):
        for aid in sorted(assignments):
            records = await client.pages(
                f"/courses/{identifier(course_id)}/assignments/{identifier(aid)}/submissions",
                [("per_page", "100"), ("include[]", "visibility")],
            )
            if not records:
                raise GradebookError("Affected assignment returned no submission records.")
            for row in records:
                key = f'{identifier(row.get("user_id"))}:{aid}'
                if key in result or identifier(row.get("assignment_id")) != aid:
                    raise GradebookError("Affected gradebook column returned inconsistent identities.")
                if "score" not in row:
                    raise GradebookError("Affected gradebook column omitted its grade field.")
                cell = submission_cell(row)
                result[key] = {
                    "value": row["score"],
                    "excused": cell["excused"],
                    "missing": cell["missing"],
                    "late": cell["late"],
                    "attempt": cell["attempt"],
                    "custom_grade_status_id": row.get("custom_grade_status_id"),
                }
    return result


def differences(
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
    sent: dict[str, int | float],
) -> list[dict[str, Any]]:
    """Distinguish an exact allowed score delta from any other change."""
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if key in sent and old is not None:
            old = {**old, "value": sent[key]}
        if old != new:
            changes.append({"cell": key, "expected": old, "observed": new})
    return changes


def validate_score_envelope(edits: dict[str, Any], expected: str | None) -> None:
    """Reject missing data, non-numeric operations and optional payload fields."""
    if expected is None or digest(edits) != expected:
        raise GradebookError("Exact score profile requires the matching manifest SHA-256.")
    entries = edits.get("edits")
    if (
        set(edits) != {"course_id", "snapshot_id", "edits"}
        or not isinstance(entries, list) or not 1 <= len(entries) <= 1000
    ):
        raise GradebookError("Provide 1–1000 explicitly listed score edits only.")
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"assignment_id", "user_id", "value"}
            or type(entry["value"]) is not int
            or entry["value"] < 0
            or any(
                type(entry[key]) is not str or str(int(identifier(entry[key]))) != entry[key]
                for key in ("assignment_id", "user_id")
            )
        ):
            raise GradebookError("Use exact Canvas IDs and explicit nonnegative whole points.")
