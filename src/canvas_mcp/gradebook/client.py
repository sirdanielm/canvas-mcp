"""Read-only Canvas transport with complete, same-endpoint pagination."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

MAX_SNAPSHOT_ASSIGNMENTS = 100
SNAPSHOT_TIMEOUT_SECONDS = 120


class GradebookError(Exception):
    """Safe operational error: never include Canvas bodies or credentials."""


# Parse each field before a relation-keyed mapping can discard duplicate links.
# A comma can occur inside the target or a quoted parameter.
_LINK_TARGET = re.compile(r"[ \t]*<([^<>\x00-\x20\x7f]+)>[ \t]*")
_TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
_LINK_PARAMETER = re.compile(
    rf';[ \t]*({_TOKEN})[ \t]*=[ \t]*({_TOKEN}|"(?:[^"\\\r\n]|\\.)*")[ \t]*'
)
_RELATIONS = re.compile(r"[a-z][a-z0-9.-]*(?: +[a-z][a-z0-9.-]*)*", re.ASCII | re.IGNORECASE)


def pagination_links(response: httpx.Response) -> dict[str, str]:
    """Return unambiguous Canvas page directions or hold the entire read."""
    links: dict[str, str] = {}
    invalid = "Canvas pagination link is malformed or unsupported."
    for field in response.headers.get_list("link"):
        offset = 0
        while True:
            target = _LINK_TARGET.match(field, offset)
            if not target:
                raise GradebookError(invalid)
            offset = target.end()
            relations = None
            while parameter := _LINK_PARAMETER.match(field, offset):
                offset = parameter.end()
                name, value = parameter.groups()
                if name.lower() == "anchor":
                    # A different link context cannot establish this page's successor.
                    raise GradebookError(invalid)
                if name.lower() == "rel":
                    value = value.removeprefix('"').removesuffix('"')
                    if relations is not None or not _RELATIONS.fullmatch(value):
                        raise GradebookError(invalid)
                    relations = value.lower().split()
            if not relations:
                raise GradebookError(invalid)
            for relation in relations:
                if relation == "previous":
                    relation = "prev"
                if relation in {"next", "prev"}:
                    if relation in links:
                        raise GradebookError("Canvas pagination direction is ambiguous.")
                    links[relation] = target[1]
            if offset == len(field):
                break
            if field[offset] != ",":
                raise GradebookError(invalid)
            offset += 1
    return links


class GradebookClient:
    """A dedicated GET-only client; raw identities never enter MCP results.

    The general MCP client anonymizes model-facing responses. This adapter's
    different destination is a teacher's private workbook, so it retains exact
    Canvas IDs and names locally, without changing that global privacy gate.
    """

    def __init__(self, origin: str, token: str, transport: Any = None) -> None:
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise GradebookError("Invalid Canvas origin.")
        self.origin = origin.rstrip("/")
        from .diagnostics import Diagnostics

        self.diagnostics = Diagnostics()
        self.http = httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token},
            timeout=30,
            follow_redirects=False,
            transport=transport,
        )

    async def close(self) -> None:
        await self.http.aclose()

    async def _get(self, url: str, params: Any = None) -> httpx.Response:
        from .diagnostics import failure_code, http_class

        for attempt in range(3):
            started, status, code = time.monotonic(), None, "none"
            try:
                try:
                    response = await self.http.get(url, params=params)
                    status = response.status_code
                except httpx.HTTPError as exc:
                    code = failure_code(exc)
                    raise GradebookError(
                        "Canvas read failed; previous snapshot retained."
                    ) from exc
            finally:
                self.diagnostics.emit(
                    "http",
                    component="canvas",
                    operation="get",
                    attempt=attempt + 1,
                    http_class=http_class(status),
                    failure_code=code,
                    duration_ms=(time.monotonic() - started) * 1000,
                )
            if response.status_code == 429 and attempt < 2:
                await asyncio.sleep(2**attempt)
                continue
            if response.status_code != 200:
                raise GradebookError(
                    f"Canvas read returned HTTP {response.status_code}; previous snapshot retained."
                )
            return response
        raise GradebookError("Canvas read was rate limited.")

    async def get(self, path: str, params: Any = None) -> Any:
        response = await self._get(self.origin + "/api/v1" + path, params)
        try:
            return response.json()
        except ValueError as exc:
            raise GradebookError("Canvas returned invalid JSON.") from exc

    async def pages(self, path: str, params: Any = None) -> list[dict[str, Any]]:
        initial = self.origin + "/api/v1" + path
        expected = urlsplit(initial)
        url = initial
        seen: set[str] = set()
        records: list[dict[str, Any]] = []
        for _ in range(1000):
            parsed = urlsplit(url)
            if (parsed.scheme, parsed.netloc, parsed.path) != (
                expected.scheme,
                expected.netloc,
                expected.path,
            ) or parsed.fragment:
                raise GradebookError("Canvas pagination changed origin or endpoint.")
            # Include initial parameters and HTTPX escaping in the loop check.
            try:
                request_url = str(self.http.build_request("GET", url, params=params).url)
            except (httpx.InvalidURL, ValueError):
                raise GradebookError("Canvas pagination link is invalid.") from None
            if request_url in seen:
                raise GradebookError("Canvas pagination repeated a page.")
            seen.add(request_url)
            response = await self._get(url, params)
            params = None
            try:
                page = response.json()
            except ValueError as exc:
                raise GradebookError("Canvas returned invalid JSON.") from exc
            if not isinstance(page, list) or any(not isinstance(r, dict) for r in page):
                raise GradebookError("Canvas returned an unexpected page shape.")
            records.extend(page)
            next_url = pagination_links(response).get("next")
            if not next_url:
                return records
            try:
                url = urljoin(url, next_url)
            except ValueError:
                raise GradebookError("Canvas pagination link is invalid.") from None
        raise GradebookError("Canvas pagination exceeded the safety limit.")

    async def snapshot(self, course_id: str) -> dict[str, Any]:
        try:
            # One deadline covers discovery, pagination and rate-limit backoff.
            # Callers save only a returned snapshot, never this partial read.
            async with asyncio.timeout(SNAPSHOT_TIMEOUT_SECONDS):
                return await self._snapshot(course_id)
        except TimeoutError:
            raise GradebookError(
                "Canvas snapshot exceeded the time limit; previous snapshot retained."
            ) from None

    async def snapshot_with_source_sidecar(self, course_id: str) -> dict[str, Any]:
        """Explicit private opt-in; no source mapping or scan authority implied."""
        try:
            async with asyncio.timeout(SNAPSHOT_TIMEOUT_SECONDS):
                return await self._snapshot(course_id, include_source_sidecar=True)
        except TimeoutError:
            raise GradebookError(
                "Canvas snapshot exceeded the time limit; previous snapshot retained."
            ) from None

    async def _snapshot(
        self, course_id: str, *, include_source_sidecar: bool = False
    ) -> dict[str, Any]:
        from .model import identifier, normalize_snapshot

        if not course_id.isascii() or not course_id.isdecimal():
            raise GradebookError("Course ID must be numeric.")
        root = f"/courses/{course_id}"
        course = await self.get(root, {"include[]": "permissions"})
        if not isinstance(course, dict) or str(course.get("id")) != course_id:
            raise GradebookError("Canvas course identity did not match.")
        permissions = await self.get(
            root + "/permissions", {"permissions[]": "manage_grades"}
        )
        if (
            not isinstance(permissions, dict)
            or permissions.get("manage_grades") is not True
        ):
            raise GradebookError("Canvas did not confirm grade-management permission.")
        # Sequential reads keep request pressure low and fail before publishing
        # a snapshot if any component is incomplete.
        sections = await self.pages(root + "/sections", {"per_page": 100})
        enrollments = await self.pages(
            root + "/enrollments",
            [
                ("per_page", "100"),
                ("type[]", "StudentEnrollment"),
                ("state[]", "active"),
            ],
        )
        assignments = await self.pages(root + "/assignments", {"per_page": 100})
        assignment_ids: list[str] = []
        for assignment in assignments:
            if str(assignment.get("course_id")) != course_id:
                raise GradebookError("Canvas assignment course identity did not match.")
            if (
                assignment.get("published") is not True
                or assignment.get("grading_type") == "not_graded"
            ):
                continue
            aid = identifier(assignment.get("id"))
            if aid in assignment_ids:
                raise GradebookError("Duplicate Canvas assignment in snapshot.")
            assignment_ids.append(aid)
        if len(assignment_ids) > MAX_SNAPSHOT_ASSIGNMENTS:
            raise GradebookError("Canvas snapshot exceeds the assignment safety limit.")

        # The course-wide students/submissions endpoint can report incorrect
        # visibility. Read complete cells from each exact assignment instead;
        # never invert false, synthesize true, or merge conflicting endpoints.
        submissions: list[dict[str, Any]] = []
        for aid in assignment_ids:
            records = await self.pages(
                root + "/assignments/" + aid + "/submissions",
                {"per_page": 100, "include[]": "visibility"},
            )
            seen_users: set[str] = set()
            for record in records:
                if identifier(record.get("assignment_id")) != aid:
                    raise GradebookError(
                        "Canvas submission assignment identity did not match."
                    )
                uid = identifier(record.get("user_id"))
                if uid in seen_users:
                    raise GradebookError("Duplicate Canvas submission in snapshot.")
                seen_users.add(uid)
            submissions.extend(records)
        snapshot = normalize_snapshot(
            self.origin, course, sections, enrollments, assignments, submissions
        )
        if not include_source_sidecar:
            return snapshot
        from .source_carrier import capture_source_sidecar

        return {
            "snapshot": snapshot,
            "source_sidecar": capture_source_sidecar(snapshot, submissions),
        }
