"""Independent reads of the imported bank, quiz, backing assignment and live sample counts."""

from __future__ import annotations

import html
import re
from collections import Counter
from decimal import Decimal

from ..course_history.api import numeric
from ..course_history.journal import require
from . import api, cartridge
from .profile import Profile, Row


def plain(value: object) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(value or ""))).split())


def decimal(v: object) -> Decimal:
    value = str(v)
    require(
        re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", value), "INVALID_SAVED_NUMBER"
    )
    return Decimal(value)


def compare_cases(row: Row, q: Row, *, expect_weight: bool = True) -> None:
    require(len(row["answers"]) == len(q["sets"]) == 12, "BANK_NUMERIC_SETS")
    require(
        sorted(
            (v["name"], decimal(v["min"]), decimal(v["max"]), decimal(v["scale"]))
            for v in row["variables"]
        )
        == sorted(
            (v["name"], decimal(v["low"]), decimal(v["high"]), decimal(v["scale"]))
            for v in q["variables"]
        ),
        "BANK_VARIABLES",
    )
    expected = sorted(
        (sorted((k, decimal(v)) for k, v in s["values"].items()), decimal(s["answer"]))
        for s in q["sets"]
    )
    actual = sorted(
        (
            sorted((v["name"], decimal(v["value"])) for v in s["variables"]),
            decimal(s["answer"]),
        )
        for s in row["answers"]
    )
    require(
        actual == expected
        and (
            not expect_weight
            or all(decimal(s["weight"]) == 100 for s in row["answers"])
        ),
        "BANK_NUMERIC_VALUES",
    )


def compare_bank(rows: list[Row], expected: list[Row], bid: str) -> Row:
    require(len(rows) == len(expected), "BANK_COUNT")
    expected_by_id = {q["id"]: q for q in expected}
    counts: Counter[str] = Counter()
    for row in api.unique(rows):
        require(
            numeric(row["assessment_question_bank_id"]) == bid, "WRONG_QUESTION_BANK"
        )
        key = plain(row.get("question_name")).split(" ")[-1]
        require(key in expected_by_id, "UNMATCHED_QUESTION_ID")
        q = expected_by_id.pop(key)
        kind = q["kind"]
        require(
            row["question_type"]
            == {
                "written": "essay_question",
                "mc": "multiple_choice_question",
                "formula": "calculated_question",
            }[kind],
            "BANK_TYPE",
        )
        require(
            float(row["points_possible"]) == (4 if kind == "written" else 2),
            "BANK_POINTS",
        )
        stem = q["stem"]
        if kind == "formula":
            stem = re.sub(r"\x60([ab])\x60", r"[\1]", stem)
        joined = " ".join(
            [stem] + [q[k] for k in ("instruction", "context") if q.get(k)]
        )
        require(
            plain(row.get("question_text")) == " ".join(joined.split()), "BANK_TEXT"
        )
        if kind == "mc":
            choices = row["answers"]
            texts = [plain(c.get("html") or c.get("text")) for c in choices]
            require(
                sorted(texts) == sorted(" ".join(x.split()) for x in q["options"]),
                "BANK_CHOICES",
            )
            correct = [
                text
                for text, opt in zip(texts, choices, strict=True)
                if float(opt["weight"]) == 100
            ]
            require(
                correct == [" ".join(q["options"]["ABCD".index(q["key"])].split())]
                and sum(abs(float(opt["weight"])) for opt in choices) == 100,
                "BANK_KEY",
            )
        elif kind == "formula":
            require(
                Decimal(str(row["answer_tolerance"])) == Decimal(q["tolerance"])
                and int(row["formula_decimal_places"]) == q["decimals"],
                "BANK_NUMERIC_PRECISION",
            )
            formulas = row["formulas"]
            require(
                len(formulas) == 1 and formulas[0].get("formula") == q["formula"],
                "BANK_FORMULA",
            )
            compare_cases(row, q)
        counts[kind] += 1
    require(not expected_by_id, "MISSING_BANK_ITEMS")
    return {"bank_id": bid, "count": len(rows), "item_types": dict(counts)}


async def common(p: Profile, unit: Row, r: Row, before: Row) -> Row:
    title = cartridge.common_name(unit)
    matching = [x for x in r["banks"] if x.get("title") == title]
    require(len(matching) == 1, "COMMON_BANK_NOT_UNIQUE")
    bid = numeric(matching[0]["id"])
    require(bid not in before["banks"], "BANK_ALREADY_PRESENT")
    where = f"/question_banks/{bid}"
    bank = await api.get(where, {"include_question_count": "true"})
    require(
        numeric(bank["id"]) == bid
        and bank["title"] == title
        and numeric(bank["context_id"]) == p.course
        and bank["context_type"] == "Course"
        and bank["workflow_state"] == "active",
        "COMMON_BANK_BINDING",
    )
    require(
        int(bank["assessment_question_count"]) == len(unit["items"]), "COMMON_BANK_SIZE"
    )
    questions = await api.many(where + "/questions")
    return {"status": "VERIFIED", **compare_bank(questions, unit["items"], bid)}


def verify_draws(unit: Row, items: list[Row]) -> list[Row]:
    require(len(items) == 2, "EXPECTED_TWO_GROUPS")
    groups: dict[str, Row] = {}
    for row in api.unique(items):
        require(row.get("entry_type") == "Bank", "BANK_LINK_REQUIRED")
        entry = row["entry"]
        require(entry.get("archived") is False, "INACTIVE_BANK")
        title = entry["title"]
        require(title not in groups, "DUPLICATE_BANK")
        groups[title] = row
    results = []
    for kind, draw in (("mc", 13), ("formula", 2)):
        name = unit["banks"][kind]
        require(name in groups, "WRONG_BANK_TITLE")
        row = groups[name]
        bank = row["entry"]
        size = len(unit["pool"][kind])
        require(
            str(bank["entry_count"]) == str(bank["item_entry_count"]) == str(size),
            "WRONG_BANK_SIZE",
        )
        require(str(row["properties"]["sample_num"]) == str(draw), "WRONG_DRAW")
        require(float(row["points_possible"]) == 2, "WRONG_POINTS_PER_ITEM")
        results.append(
            {
                "kind": kind,
                "bank_id": numeric(bank["id"]),
                "size": size,
                "draw": draw,
                "points": 2,
            }
        )
    require(len({g["bank_id"] for g in results}) == 2, "SAME_BANK_TWICE")
    return results


async def review(p: Profile, unit: Row, r: Row, before: Row) -> Row:
    title = unit["quiz"]["name"]
    assignments = [x for x in r["assignments"] if x.get("name") == title]
    quizzes = [x for x in r["new"] if x.get("title") == title]
    require(len(assignments) == len(quizzes) == 1, "DRAFT_NOT_UNIQUE")
    aid = numeric(assignments[0]["id"])
    require(
        aid == numeric(quizzes[0]["id"])
        and aid not in before["assignments"]
        and aid not in before["new"],
        "DRAFT_ASSIGNMENT_LINK",
    )
    course = f"/courses/{p.course}"
    path = course + f"/quizzes/{aid}"
    ap = course + f"/assignments/{aid}"
    assignment = await api.get(ap)
    quiz = await api.get(path, api_root="quiz")
    items = await api.many(path + "/items", api_root="quiz")
    after = await api.get(ap)
    for actual in (assignment, after, quiz):
        require(
            numeric(actual["id"]) == aid and actual.get("published") is False,
            "DRAFT_VISIBILITY",
        )
        require(
            float(actual["points_possible"]) == 30
            and all(actual.get(k) is None for k in ("due_at", "lock_at", "unlock_at")),
            "DRAFT_POINTS_OR_DATES",
        )
    for a in (assignment, after):
        require(
            numeric(a["course_id"]) == p.course
            and a["name"] == title
            and a.get("is_quiz_lti_assignment") is True
            and a.get("post_to_sis") is False,
            "ASSIGNMENT_SETTINGS",
        )
    require(quiz["title"] == title, "DRAFT_TITLE")
    settings = quiz.get("quiz_settings") or {}
    attempts = settings.get("multiple_attempts") or {}
    options = {
        k: settings.get(k)
        for k in ("shuffle_questions", "shuffle_answers", "calculator_type")
    }
    for k in (
        "multiple_attempts_enabled",
        "attempt_limit",
        "score_to_keep",
        "attempt_limit_enabled",
    ):
        options[k] = attempts.get(k)
    if not items:
        # A completed cartridge can briefly have a bare New Quizzes shell.
        return {
            "status": "HELD",
            "reason": "EMPTY_QUIZ",
            "assignment_id": aid,
            "published": False,
            "assignment_published": False,
        }
    groups = verify_draws(unit, items)
    view = settings.get("result_view_settings", {})
    require(
        isinstance(view, dict)
        and view.get("result_view_restricted") is True
        and view.get("display_item_correct_answer") is False,
        "REVIEW_ANSWER_VISIBILITY",
    )
    require(
        options["shuffle_questions"] is True
        and options["shuffle_answers"] is True
        and options["calculator_type"] == "scientific"
        and options["multiple_attempts_enabled"] is True
        and options["score_to_keep"] == "highest"
        and (
            options["attempt_limit"] is False
            or options["attempt_limit_enabled"] is False
        ),
        "REVIEW_QUIZ_SETTINGS",
    )
    return {
        "status": "VERIFIED",
        "quiz_id": aid,
        "assignment_id": aid,
        "points": 30,
        "published": False,
        "assignment_published": False,
        "post_to_sis": False,
        "due_at": None,
        "lock_at": None,
        "unlock_at": None,
        "submission_types": after["submission_types"],
        "groups": groups,
        "settings": options,
        "answer_visibility": {
            k: view[k]
            for k in ("result_view_restricted", "display_item_correct_answer")
        },
    }


async def readback(p: Profile, unit: Row, part: str, snap: Row, before: Row) -> Row:
    r = snap["resources"]
    if part == "common":
        return await common(p, unit, r, before)
    return await review(p, unit, r, before)
