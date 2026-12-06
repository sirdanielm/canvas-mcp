"""Protected GET refreshes that preserve every Edit field and its baseline.

This planner has no Google or Canvas write transport. Working tabs are opaque:
their formulas, extra cells and notes are included in native preservation checks
but never parsed as grade proposals. Full-sync and publication guards stay separate.
"""

from __future__ import annotations

import copy
import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from . import native
from .client import GradebookClient, GradebookError
from .model import digest, identifier
from .refresh import build_requests, cell
from .store import Store
from .workbook import column_name, edits_from_cells

MODE = "GET_ONLY"
_KINDS = {
    "updateSheetProperties",
    "repeatCell",
    "updateCells",
    "updateDimensionProperties",
    "updateBorders",
}


def _display_policy(binding: dict[str, Any]) -> dict[str, Any] | None:
    """Read an exact operator-owned display scope, never discover live bindings."""
    policy = binding.get("get_whole_number_display")
    if policy is None:
        return None
    fields = {"origin", "spreadsheet_id", "course_id", "assignment_ids"}
    if (
        type(policy) is not dict
        or set(policy) != fields
        or type(policy["origin"]) is not str
        or re.fullmatch(r"https?://[^/\s?#]+", policy["origin"]) is None
        or type(policy["spreadsheet_id"]) is not str
        or not policy["spreadsheet_id"]
        or type(policy["course_id"]) is not str
        or re.fullmatch(r"[1-9][0-9]*", policy["course_id"]) is None
        or type(policy["assignment_ids"]) is not list
        or not 1 <= len(policy["assignment_ids"]) <= 100
        or any(
            type(a) is not str or re.fullmatch(r"[1-9][0-9]*", a) is None
            for a in policy["assignment_ids"]
        )
        or len(set(policy["assignment_ids"])) != len(policy["assignment_ids"])
    ):
        raise GradebookError("GET display policy is invalid.")
    return policy


def validate_get_workbook(
    raw: dict[str, Any], bindings: dict[str, Any]
) -> dict[str, dict[str, dict[str, Any]]]:
    """Validate GET ownership without interpreting or constraining Edit data."""
    state = native._state(raw)
    if not isinstance(bindings, dict) or not 1 <= len(bindings) <= 10:
        raise GradebookError("GET refresh requires bounded configured bindings.")
    claimed: set[int] = set()
    result = {}
    for course, binding in bindings.items():
        if (
            type(course) is not str
            or not course.strip()
            or not isinstance(binding, dict)
        ):
            raise GradebookError("GET refresh workbook binding differs.")
        sheet_ids = binding.get("sheets")
        names = binding.get("tab_names")
        if (
            type(binding.get("spreadsheet_id")) is not str
            or binding["spreadsheet_id"] != state["spreadsheetId"]
            or not isinstance(sheet_ids, dict)
            or set(sheet_ids) != native.ROLES
            or not isinstance(names, dict)
            or set(names) != native.ROLES
        ):
            raise GradebookError("GET refresh workbook binding differs.")
        if (
            any(type(value) is not int or value < 0 for value in sheet_ids.values())
            or len(set(sheet_ids.values())) != len(native.ROLES)
            or any(
                type(value) is not str or not value.strip() for value in names.values()
            )
            or len(set(names.values())) != len(native.ROLES)
            or type(binding.get("label")) is not str
            or not binding["label"].strip()
            or type(binding.get("working_protection_id")) is not int
            or binding["working_protection_id"] < 0
            or type(binding.get("course_id")) not in (str, int)
        ):
            raise GradebookError("GET refresh workbook binding differs.")
        course_id = identifier(binding["course_id"])
        _display_policy(binding)
        mapped = {}
        for role in sorted(native.ROLES):
            sid = sheet_ids[role]
            sheet = state["sheets"].get(sid)
            if (
                sid in claimed
                or sheet is None
                or sheet["properties"]["title"] != names[role]
            ):
                raise GradebookError("GET refresh sheet identity or name differs.")
            claimed.add(sid)
            if role == "Working":
                continue  # No literal parser: all Edit fields remain opaque.
            mapped[role] = native._literal_cells(sheet)
            if not any(
                native._whole_sheet(p, sid) and not p.get("unprotectedRanges")
                for p in sheet["protectedRanges"]
            ):
                raise GradebookError("GET or metadata protection differs.")
            if role == "_Sync":
                if not sheet["properties"].get("hidden", False):
                    raise GradebookError("GET metadata sheet is no longer hidden.")
            else:
                grid = sheet["properties"]["gridProperties"]
                if (
                    grid.get("frozenRowCount", 0) != 5
                    or grid.get("frozenColumnCount", 0) != 2
                    or not sheet["rowMetadata"].get("4", {}).get("hiddenByUser", False)
                    or not sheet["columnMetadata"]
                    .get("0", {})
                    .get("hiddenByUser", False)
                ):
                    raise GradebookError("GET identity headers changed.")
                last_row, columns = native._shape(mapped[role])
                for address, item in sheet["cells"].items():
                    row, col = map(int, address.split(":"))
                    if (row >= last_row or col >= columns) and any(
                        key in item for key in ("userEnteredValue", "note")
                    ):
                        raise GradebookError("GET data exceeds its mapped grid.")
                _axes(mapped[role])
        sync = mapped["_Sync"]
        if (
            str(sync.get("B1")) != "1"
            or not isinstance(sync.get("B2"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", sync["B2"])
            or str(sync.get("B3")) != course_id
            or not isinstance(sync.get("B4"), str)
        ):
            raise GradebookError("GET metadata course or baseline differs.")
        result[course] = mapped
    return result


def _axes(cells: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Read exact keys in physical order, rejecting duplicates and blank gaps."""
    last_row, columns = native._shape(cells)
    students = [identifier(cells[f"A{row}"]) for row in range(6, last_row + 1)]
    assignments = [
        identifier(cells[f"{column_name(col)}5"]) for col in range(3, columns + 1)
    ]
    if len(set(students)) != len(students) or len(set(assignments)) != len(assignments):
        raise GradebookError("GET identity keys are duplicated.")
    return students, assignments


def _ordered(current: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    students, assignments = _axes(old)
    ordered = copy.deepcopy(current)
    for name, existing in (("students", students), ("assignments", assignments)):
        by_id = {item["id"]: item for item in ordered[name]}
        if len(by_id) != len(ordered[name]):
            raise GradebookError("Fresh GET snapshot contains duplicate keys.")
        known = set(existing)
        ordered[name] = [by_id[key] for key in existing if key in by_id] + [
            item for item in ordered[name] if item["id"] not in known
        ]
    return ordered


def _request_sid(request: dict[str, Any]) -> int | None:
    if len(request) != 1:
        raise GradebookError("GET refresh contains an invalid request.")
    kind, data = next(iter(request.items()))
    if kind == "updateSheetProperties":
        return int(data["properties"]["sheetId"])
    if kind == "updateCells":
        return int(data["start"]["sheetId"])
    if kind in {"repeatCell", "updateDimensionProperties", "updateBorders"}:
        return int(data["range"]["sheetId"])
    return None


def _configured_number_display(
    requests: list[dict[str, Any]],
    current: dict[str, Any],
    binding: dict[str, Any],
    state: dict[str, Any],
) -> None:
    """Whole-number display for explicitly configured 100-point GET targets."""
    policy = _display_policy(binding)
    if policy is None:
        return
    book_id = policy["spreadsheet_id"]
    if (
        current.get("origin") != policy["origin"]
        or binding.get("spreadsheet_id") != book_id
        or state.get("spreadsheetId") != book_id
        or current.get("course_id") != policy["course_id"]
        or current.get("course_id") != identifier(binding["course_id"])
    ):
        return
    for request in requests:
        update = request.get("updateCells")
        if update is None or update["start"]["sheetId"] != binding["sheets"]["Canvas"]:
            continue
        for column, assignment in enumerate(current["assignments"], 2):
            if (
                assignment["id"] not in policy["assignment_ids"]
                or type(assignment.get("points_possible")) not in (int, float)
                or assignment["points_possible"] != 100
                or assignment.get("grading_type") != "points"
            ):
                continue
            for row in update["rows"][5:]:
                grade = row["values"][column]
                value = grade.get("userEnteredValue", {})
                if set(value) == {"numberValue"} and type(value["numberValue"]) in (
                    int,
                    float,
                ):
                    # Points out of 100 need NUMBER, not a multiplying percent format.
                    grade["userEnteredFormat"]["numberFormat"] = {
                        "type": "NUMBER",
                        "pattern": "0",
                    }


def _requests(
    current: dict[str, Any],
    current_id: str,
    binding: dict[str, Any],
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    sid = binding["sheets"]["Canvas"]
    sheet = state["sheets"][sid]
    old = native._literal_cells(sheet)
    students, assignments = _axes(old)
    grid = sheet["properties"]["gridProperties"]
    if max(len(students), len(current["students"])) + 5 > grid["rowCount"]:
        raise GradebookError("GET refresh requires an explicit row expansion.")
    generated = build_requests(
        current,
        current,
        current_id,
        binding,
        {"students": students, "assignments": assignments},
        0,
    )
    selected = []
    for request in generated:
        kind = next(iter(request))
        if kind in _KINDS and _request_sid(request) == sid:
            if kind == "updateSheetProperties":
                props = request[kind]["properties"]["gridProperties"]
                props["columnCount"] = max(grid["columnCount"], props["columnCount"])
            selected.append(request)
    if len(selected) != 7:
        raise GradebookError("Canonical GET renderer request contract changed.")
    _configured_number_display(selected, current, binding, state)
    # B2 is the immutable Working baseline. Only fresh observation fields move.
    for row_index, value in ((4, current["fetched_at"]), (8, current_id)):
        selected.append(
            {
                "updateCells": {
                    "start": {
                        "sheetId": binding["sheets"]["_Sync"],
                        "rowIndex": row_index,
                        "columnIndex": 1,
                    },
                    "rows": [{"values": [cell(value)]}],
                    "fields": "userEnteredValue",
                }
            }
        )
    return selected


async def prepare_get_only_refresh(
    client: GradebookClient,
    store: Store,
    course: str,
    binding: dict[str, Any],
    before_raw: dict[str, Any],
) -> dict[str, Any]:
    """Fetch one complete Canvas snapshot and prepare protected GET changes only."""
    views = validate_get_workbook(before_raw, {course: binding})[course]
    course_id = identifier(binding.get("course_id"))
    sync = views["_Sync"]
    baseline = store.load("snapshot", sync["B2"])
    if sync["B4"] != client.origin or (
        baseline.get("course_id"),
        baseline.get("origin"),
    ) != (course_id, client.origin):
        raise GradebookError("GET baseline course or origin differs.")
    current = await client.snapshot(course_id)
    if (current.get("course_id"), current.get("origin")) != (course_id, client.origin):
        raise GradebookError("Fresh GET snapshot course or origin differs.")
    current = _ordered(current, views["Canvas"])
    current_id, _ = store.save("snapshot", current)
    plan = {
        "schema_version": 1,
        "mode": MODE,
        "course": course,
        "course_id": course_id,
        "origin": client.origin,
        "created_at": datetime.now(UTC).isoformat(),
        "binding_digest": digest(binding),
        "input_fingerprint": native.fingerprint(before_raw),
        "previous_baseline_id": sync["B2"],
        "baseline_id": sync["B2"],
        "canvas_snapshot_id": current_id,
        "edit_preserved": True,
        "batch_update": {
            "spreadsheet_id": binding["spreadsheet_id"],
            "requests": _requests(
                current, current_id, binding, native._state(before_raw)
            ),
        },
    }
    plan_id, path = store.save("refresh", plan)
    return {**plan, "refresh_id": plan_id, "local_file": str(path)}


def _valid_blank_tail_text_format(value: dict[str, Any]) -> bool:
    """Admit only concrete native font/color facts, never malformed lookalikes."""
    for key, item in value.items():
        if key == "fontFamily":
            if type(item) is not str or not item.strip():
                return False
        elif key == "fontSize":
            if type(item) not in (int, float) or not math.isfinite(item) or item <= 0:
                return False
        elif key == "foregroundColor":
            if type(item) is not dict or set(item) - {"red", "green", "blue", "alpha"}:
                return False
            if any(
                type(channel) not in (int, float)
                or not math.isfinite(channel)
                or not 0 <= channel <= 1
                for channel in item.values()
            ):
                return False
        else:
            return False
    return bool(value)


def _new_column_blank_tail_styles(
    before: dict[str, Any],
    expected: dict[str, Any],
    actual: dict[str, Any],
    bindings: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Check native blank-tail formatting against the preserved right edge.

    Preserve the historical short-tail shapes. Other accepted formatting
    must match the entire contiguous band in the saved preimage.
    """
    compared = copy.deepcopy(actual)
    admitted: list[dict[str, Any]] = []
    for binding in bindings.values():
        sid = binding["sheets"]["Canvas"]
        prior, want, got = (s["sheets"][sid] for s in (before, expected, actual))
        old_cols = prior["properties"]["gridProperties"]["columnCount"]
        new_cols = want["properties"]["gridProperties"]["columnCount"]
        growth = new_cols - old_cols
        if growth <= 0 or got["properties"] != want["properties"]:
            continue
        body_end = max(
            native._shape(native._literal_cells(prior))[0],
            native._shape(native._literal_cells(want))[0],
        )
        grid_rows = want["properties"]["gridProperties"]["rowCount"]
        short_end = min(body_end + 2, grid_rows)
        band_end = body_end
        # Bound the candidate by the old right edge; observed formatting
        # must never determine which cells can be admitted.
        while band_end < grid_rows and prior["cells"].get(
            f"{band_end}:{old_cols - 1}", {}
        ).get("userEnteredFormat", {}).get("textFormat"):
            band_end += 1
        band_count = growth * (band_end - body_end)
        if growth > 2 and band_count > len(got["cells"]):
            continue
        comparison_end = max(short_end, band_end) if growth <= 2 else band_end

        pending: list[tuple[int, str, dict[str, Any]]] = []
        for row in range(body_end, comparison_end):
            for column in range(old_cols, new_cols):
                address, anchor = f"{row}:{column}", f"{row}:{old_cols - 1}"
                original = copy.deepcopy(prior["cells"].get(anchor, {}))
                desired = copy.deepcopy(want["cells"].get(address, {}))
                observed = copy.deepcopy(got["cells"].get(address, {}))
                for item in (original, desired, observed):
                    item.get("userEnteredFormat", {}).pop("borders", None)
                original, desired, observed = (
                    native._clean(x) for x in (original, desired, observed)
                )
                style = original.get("userEnteredFormat", {})
                if (
                    desired
                    or set(original) != {"userEnteredFormat"}
                    or set(style) != {"textFormat", "verticalAlignment"}
                    or not isinstance(style["textFormat"], dict)
                    or not set(style["textFormat"])
                    <= {"fontFamily", "fontSize", "foregroundColor"}
                    or not _valid_blank_tail_text_format(style["textFormat"])
                    or style["verticalAlignment"] not in {"TOP", "MIDDLE", "BOTTOM"}
                    or set(observed) != {"userEnteredFormat"}
                    or digest(observed["userEnteredFormat"]) != digest(style)
                ):
                    continue
                pending.append(
                    (
                        row,
                        address,
                        {
                            "sheet_id": sid,
                            "cell": f"{column_name(column + 1)}{row + 1}",
                            "anchor_cell": f"{column_name(old_cols)}{row + 1}",
                            "expected": copy.deepcopy(want["cells"].get(address, {})),
                            "actual": copy.deepcopy(got["cells"][address]),
                            "anchor_before": copy.deepcopy(prior["cells"][anchor]),
                        },
                    )
                )
        complete_band = len(pending) == band_count
        if growth > 2 and not complete_band:
            continue
        if growth == 2 and (band_count == 4 or not complete_band):
            # Preserve the established two-row result and receipt label.
            pending = [item for item in pending if item[0] < short_end]
            if len(pending) != 4:
                continue
            rule = "two-new-columns-four-blank-tail-styles-v1"
        elif growth > 1 or (band_end > short_end and complete_band):
            rule = "new-columns-complete-blank-tail-style-band-v1"
        else:
            # An incomplete band can only match the previously allowed first
            # two rows. The final comparison still checks every remaining cell.
            pending = [item for item in pending if item[0] < short_end]
            rule = "new-column-blank-tail-style-v1"
        for _, address, evidence in pending:
            compared["sheets"][sid]["cells"].pop(address, None)
            admitted.append({**evidence, "rule": rule})
    return compared, admitted


def inspect_get_proposal_drift(
    before: dict[str, Any],
    after: dict[str, Any],
    plans: Any,
    store: Store,
    bindings: dict[str, Any],
) -> dict[str, Any]:
    """Prove the GET result and isolate exactly one changed proposal tab."""
    def annotations(raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "named_ranges": raw.get("namedRanges"),
            "merges": {
                sheet["properties"]["sheetId"]: sheet.get("merges")
                for sheet in raw["sheets"]
            },
        }

    report: dict[str, Any] = {}
    verify_get_only_output(
        before, after, plans, store, bindings, postcondition_report=report,
        _inspect_proposal_drift=True,
    )
    annotations_digest = digest(annotations(before))
    if digest(annotations(after)) != annotations_digest:
        raise GradebookError("Proposal-drift recovery requires unchanged merges and named ranges.")
    return {**report, "annotations_sha256": annotations_digest}


def _proposal_drift(
    expected: dict[str, Any], actual: dict[str, Any], bound_ids: set[int],
) -> dict[str, Any]:
    expected_sheets, actual_sheets = expected["sheets"], actual["sheets"]
    if expected["spreadsheetId"] != actual["spreadsheetId"] or set(expected_sheets) != set(actual_sheets):
        raise GradebookError("Proposal-drift recovery requires the original tab inventory.")
    changed = [sid for sid in expected_sheets if digest(expected_sheets[sid]) != digest(actual_sheets[sid])]
    if len(changed) != 1 or changed[0] in bound_ids:
        raise GradebookError("Proposal-drift recovery requires exactly one changed reference tab.")
    sid = changed[0]
    prior, current = expected_sheets[sid], actual_sheets[sid]
    old_properties = copy.deepcopy(prior["properties"])
    new_properties = copy.deepcopy(current["properties"])
    old_rows = old_properties["gridProperties"].pop("rowCount")
    new_rows = new_properties["gridProperties"].pop("rowCount")
    if (
        old_properties["title"] != "Grader Proposals"
        or old_properties != new_properties
        or new_rows < old_rows
        or prior.get("columnMetadata") != current.get("columnMetadata")
        or digest(prior.get("protectedRanges")) != digest(current.get("protectedRanges"))
        or digest(prior.get("conditionalFormats")) != digest(current.get("conditionalFormats"))
        or digest(prior.get("basicFilter")) != digest(current.get("basicFilter"))
    ):
        raise GradebookError("Proposal-drift recovery requires the same proposal tab and controls.")
    old_cells, new_cells = prior.get("cells", {}), current.get("cells", {})
    cell_fields: Counter[str] = Counter()
    changed_cells = 0
    for key in old_cells.keys() | new_cells.keys():
        old_cell, new_cell = old_cells.get(key, {}), new_cells.get(key, {})
        changed = [
            field for field in old_cell.keys() | new_cell.keys()
            if digest(old_cell.get(field)) != digest(new_cell.get(field))
        ]
        if changed:
            changed_cells += 1
            cell_fields.update(changed)
    return {
        "sheet_id": sid,
        "expected_tab_sha256": digest(prior),
        "observed_tab_sha256": digest(current),
        "changed_cells": changed_cells,
        "changed_cell_fields": dict(cell_fields),
        "changed_native_fields": sorted(
            key for key in prior.keys() | current.keys()
            if key != "cells" and prior.get(key) != current.get(key)
        ),
    }


def verify_get_only_output(
    before: dict[str, Any],
    after: dict[str, Any],
    plans: Any,
    store: Store,
    bindings: dict[str, Any],
    *,
    postcondition_report: dict[str, Any] | None = None,
    _inspect_proposal_drift: bool = False,
) -> None:
    """Verify complete GET observations and every preserved native field."""
    if postcondition_report is not None and (
        type(postcondition_report) is not dict or postcondition_report
    ):
        raise GradebookError("Empty postcondition report output required.")
    views = validate_get_workbook(before, bindings)
    output = validate_get_workbook(after, bindings)
    expected = native._state(before)
    iterable = list(plans.values()) if isinstance(plans, dict) else list(plans)
    if len(iterable) != len(bindings) or {p.get("course") for p in iterable} != set(
        bindings
    ):
        raise GradebookError("GET verification requires every configured course.")
    for plan in iterable:
        course = plan["course"]
        binding = bindings[course]
        sync = views[course]["_Sync"]
        current_id = plan["canvas_snapshot_id"]
        current = store.load("snapshot", current_id)
        if (
            plan.get("mode") != MODE
            or plan.get("binding_digest") != digest(binding)
            or plan.get("input_fingerprint") != native.fingerprint(before)
            or plan.get("baseline_id") != sync["B2"]
            or plan.get("previous_baseline_id") != sync["B2"]
            or plan["batch_update"]["spreadsheet_id"] != before["spreadsheetId"]
            or (current.get("course_id"), current.get("origin"))
            != (identifier(binding["course_id"]), sync["B4"])
        ):
            raise GradebookError("GET refresh plan binding or provenance differs.")
        requests = _requests(current, current_id, binding, native._state(before))
        if plan["batch_update"]["requests"] != requests:
            raise GradebookError(
                "GET refresh requests differ from canonical projection."
            )
        native._apply_requests(expected, requests, binding)
        surrogate = {
            "Working": output[course]["Canvas"],
            "_Sync": {
                "B1": 1,
                "B2": current_id,
                "B3": current["course_id"],
                "B4": current["origin"],
            },
        }
        if edits_from_cells(surrogate, current)["edits"]:
            raise GradebookError("GET readback differs from its complete snapshot.")
    owned = {binding["sheets"]["Canvas"] for binding in bindings.values()}
    actual = native._state(after)
    compared, admitted = _new_column_blank_tail_styles(
        native._state(before), expected, actual, bindings
    )
    wanted, observed = native._comparable(expected, owned), native._comparable(compared, owned)
    if _inspect_proposal_drift:
        bound_ids = {sid for binding in bindings.values() for sid in binding["sheets"].values()}
        drift = _proposal_drift(wanted, observed, bound_ids)
        if postcondition_report is None:
            raise GradebookError("Proposal-drift inspection requires a report.")
        postcondition_report.update(
            contract="GET_ONLY_PROPOSAL_DRIFT_V1",
            before_fingerprint=native.fingerprint(before),
            after_fingerprint=native.fingerprint(after),
            proposal_drift=drift,
            inherited_style_cells=len(admitted),
        )
        return
    if digest(wanted) != digest(observed):
        raise GradebookError(
            "GET refresh native readback differs; never replay writes."
        )
    if postcondition_report is not None:
        postcondition_report.update(
            {
                "contract": "GET_ONLY_MATERIALIZATION_V1",
                "before_fingerprint": native.fingerprint(before),
                "actual_after_fingerprint": native.fingerprint(after),
                "canonical_expected_sha256": digest(expected),
                "comparison_sha256": digest(compared),
                "plan_sha256s": [digest(p) for p in iterable],
                "admitted_differences": admitted,
                "original_artifacts_unchanged": True,
                "replay_authorized": False,
            }
        )
