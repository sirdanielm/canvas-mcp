"""Offline comparison of already-captured, explicitly scoped native cell data.

No client, authority, once-history decision, or write capability is provided.
The caller must independently authenticate the capture and its registration.
"""

from __future__ import annotations

import json
import math
from typing import Any


class ObservationHold(ValueError):
    """The supplied fictional or future native observation cannot be compared."""


FIELDS = frozenset({"userEnteredValue", "effectiveValue", "note", "dataValidation"})


def compare_targets(expected: list[dict[str, Any]], capture: dict[str, Any]) -> dict[str, Any]:
    """Compare exact supplied targets; never establish admission or global uniqueness.

    The capture adapter must explicitly report every requested field, using None
    for an observed absent field. This function cannot authenticate that assertion.
    """
    if type(expected) is not list or not expected or type(capture) is not dict:
        raise ObservationHold("SCOPED_INPUT_REQUIRED")
    if set(capture) != {"workbook_id", "fields", "targets", "metadata_before", "metadata_after"}:
        raise ObservationHold("COMPLETE_CAPTURE_REQUIRED")
    if type(capture["fields"]) is not list or not all(type(f) is str for f in capture["fields"]) or set(capture["fields"]) != FIELDS or len(capture["fields"]) != len(FIELDS):
        raise ObservationHold("EXACT_FIELDS_REQUIRED")
    before, after = capture["metadata_before"], capture["metadata_after"]
    if type(before) is not dict or type(after) is not dict or set(before) != {"protectedRanges", "namedRanges", "sheetProperties"}:
        raise ObservationHold("PROTECTION_METADATA_REQUIRED")
    if type(before["protectedRanges"]) is not list or type(before["namedRanges"]) is not list or type(before["sheetProperties"]) is not dict:
        raise ObservationHold("PROTECTION_METADATA_INVALID")
    try:
        stable = json.dumps(before, sort_keys=True, allow_nan=False) == json.dumps(after, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        raise ObservationHold("PROTECTION_METADATA_INVALID") from None
    if not stable:
        raise ObservationHold("METADATA_DRIFT")
    actual = capture["targets"]
    if type(actual) is not list or len(actual) != len(expected):
        raise ObservationHold("TARGET_COUNT_CHANGED")
    outcomes: list[str] = []
    seen: set[tuple[str, str]] = set()
    for spec, observed in zip(expected, actual, strict=True):
        if type(spec) is not dict or set(spec) != {"workbook_id", "sheet_id", "sheet_name", "cell", "uid", "assignment_id", "maximum"}:
            raise ObservationHold("TARGET_BINDING_INVALID")
        if not all(type(spec[k]) is str and spec[k] for k in ("workbook_id", "sheet_name", "cell", "uid", "assignment_id")) or type(spec["sheet_id"]) is not int or spec["sheet_id"] < 0:
            raise ObservationHold("TARGET_BINDING_INVALID")
        if type(observed) is not dict or set(observed) != {"sheet_id", "sheet_name", "cell", "uid_cell", "assignment_cell", "maximum_cell", "target_cell"}:
            raise ObservationHold("TARGET_OBSERVATION_INVALID")
        if type(observed["sheet_id"]) is not int or capture["workbook_id"] != spec["workbook_id"] or any(observed[k] != spec[k] for k in ("sheet_id", "sheet_name", "cell")):
            raise ObservationHold("TARGET_SCOPE_CHANGED")
        key = (spec["sheet_name"], spec["cell"])
        if key in seen:
            raise ObservationHold("DUPLICATE_TARGET")
        seen.add(key)
        for key_name, cell_name in (("uid", "uid_cell"), ("assignment_id", "assignment_cell")):
            value = observed[cell_name]
            if type(value) is not dict or set(value) != {"stringValue"} or type(value["stringValue"]) is not str or value["stringValue"] != spec[key_name]:
                raise ObservationHold("LITERAL_AXIS_CHANGED")
        maximum = observed["maximum_cell"]
        if type(spec["maximum"]) not in (int, float) or not math.isfinite(spec["maximum"]) or type(maximum) is not dict or set(maximum) != {"numberValue"} or type(maximum["numberValue"]) not in (int, float) or maximum["numberValue"] != spec["maximum"]:
            raise ObservationHold("MAXIMUM_CHANGED")
        cell = observed["target_cell"]
        if type(cell) is not dict or set(cell) != FIELDS:
            raise ObservationHold("TARGET_FIELDS_INCOMPLETE")
        if cell["userEnteredValue"] is not None or cell["effectiveValue"] is not None:
            raise ObservationHold("TARGET_NONBLANK_OR_FORMULA")
        if cell["note"] not in (None, "") or type(cell["dataValidation"]) is not dict:
            raise ObservationHold("TARGET_NOTE_OR_VALIDATION_HOLD")
        outcomes.append("SCOPED_FIELDS_MATCH")
    return {"observations": outcomes, "source_authenticated": False, "protection_authorized": False, "axis_uniqueness_verified": False, "once_history_verified": False, "write_authorized": False}
