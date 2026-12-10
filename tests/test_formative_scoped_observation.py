"""Fictional, offline comparisons; no School data or transport."""

import copy
import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).parents[1] / "src/canvas_mcp/gradebook/formative_scoped_observation.py"
SPEC = importlib.util.spec_from_file_location("fictional_scoped_observation", PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ScopedObservationTests(unittest.TestCase):
    def setUp(self):
        self.expected = [{"workbook_id": "fictional", "sheet_id": 7, "sheet_name": "Core", "cell": "C6", "uid": "123", "assignment_id": "456", "maximum": 20}]
        self.cell = {"userEnteredValue": None, "effectiveValue": None, "note": None, "dataValidation": {"condition": "fictional"}}
        self.capture = {"workbook_id": "fictional", "fields": list(MODULE.FIELDS), "metadata_before": {"protectedRanges": [], "namedRanges": [], "sheetProperties": {}}, "metadata_after": {"protectedRanges": [], "namedRanges": [], "sheetProperties": {}}, "targets": [{"sheet_id": 7, "sheet_name": "Core", "cell": "C6", "uid_cell": {"stringValue": "123"}, "assignment_cell": {"stringValue": "456"}, "maximum_cell": {"numberValue": 20}, "target_cell": self.cell}]}

    def test_valid_observation_never_authorizes(self):
        result = MODULE.compare_targets(self.expected, self.capture)
        self.assertEqual(result["observations"], ["SCOPED_FIELDS_MATCH"])
        self.assertFalse(result["source_authenticated"])
        self.assertFalse(result["protection_authorized"])
        self.assertFalse(result["axis_uniqueness_verified"])
        self.assertFalse(result["once_history_verified"])
        self.assertFalse(result["write_authorized"])

    def test_drift_or_wrong_identity_holds(self):
        for mutation in ("uid", "assignment", "metadata", "maximum", "scope"):
            with self.subTest(mutation=mutation):
                c = copy.deepcopy(self.capture)
                if mutation == "uid":
                    c["targets"][0]["uid_cell"] = {"stringValue": "999"}
                if mutation == "assignment":
                    c["targets"][0]["assignment_cell"] = {"stringValue": "999"}
                if mutation == "metadata":
                    c["metadata_after"]["protectedRanges"] = [{}]
                if mutation == "maximum":
                    c["targets"][0]["maximum_cell"] = {"numberValue": True}
                if mutation == "scope":
                    c["targets"][0]["sheet_id"] = 8
                with self.assertRaises(MODULE.ObservationHold):
                    MODULE.compare_targets(self.expected, c)

    def test_formula_zero_note_or_missing_fields_hold(self):
        for field, value in (("userEnteredValue", {"formulaValue": '=\"\"'}), ("effectiveValue", {"numberValue": 0}), ("note", "teacher note"), ("dataValidation", None)):
            with self.subTest(field=field):
                c = copy.deepcopy(self.capture)
                c["targets"][0]["target_cell"][field] = value
                with self.assertRaises(MODULE.ObservationHold):
                    MODULE.compare_targets(self.expected, c)
        c = copy.deepcopy(self.capture)
        del c["targets"][0]["target_cell"]["note"]
        with self.assertRaises(MODULE.ObservationHold):
            MODULE.compare_targets(self.expected, c)

    def test_duplicate_target_holds(self):
        c = copy.deepcopy(self.capture)
        c["targets"].append(copy.deepcopy(c["targets"][0]))
        with self.assertRaises(MODULE.ObservationHold):
            MODULE.compare_targets(self.expected * 2, c)

    def test_two_targets_remain_independent_but_are_not_admitted(self):
        second = {**self.expected[0], "sheet_id": 8, "sheet_name": "Advanced", "cell": "D7", "uid": "234", "assignment_id": "567", "maximum": 40}
        c = copy.deepcopy(self.capture)
        c["targets"].append({"sheet_id": 8, "sheet_name": "Advanced", "cell": "D7", "uid_cell": {"stringValue": "234"}, "assignment_cell": {"stringValue": "567"}, "maximum_cell": {"numberValue": 40}, "target_cell": copy.deepcopy(self.cell)})
        result = MODULE.compare_targets(self.expected + [second], c)
        self.assertEqual(result["observations"], ["SCOPED_FIELDS_MATCH"] * 2)
        self.assertFalse(result["write_authorized"])
        c["targets"][1]["target_cell"]["effectiveValue"] = {"numberValue": 0}
        with self.assertRaises(MODULE.ObservationHold):
            MODULE.compare_targets(self.expected + [second], c)

    def test_malformed_protection_and_bool_number_drift_hold(self):
        c = copy.deepcopy(self.capture)
        c["metadata_before"]["protectedRanges"] = None
        c["metadata_after"]["protectedRanges"] = None
        with self.assertRaises(MODULE.ObservationHold):
            MODULE.compare_targets(self.expected, c)
        c = copy.deepcopy(self.capture)
        c["metadata_before"]["sheetProperties"] = {"flag": True}
        c["metadata_after"]["sheetProperties"] = {"flag": 1}
        with self.assertRaises(MODULE.ObservationHold):
            MODULE.compare_targets(self.expected, c)


if __name__ == "__main__":
    unittest.main()
