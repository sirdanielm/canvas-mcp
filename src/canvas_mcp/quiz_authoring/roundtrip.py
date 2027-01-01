"""Compare saved New Quizzes QTI and both draw groups to pinned source records."""

from __future__ import annotations

import random
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from ..course_history.cartridge import MAX_XML, xml
from ..course_history.journal import require
from .profile import Profile, Row
from .verification import compare_cases, decimal, plain


def document(z: ZipFile, name: str) -> ET.Element:
    require(z.getinfo(name).file_size <= MAX_XML, "XML_SIZE")
    doc = xml(z.read(name))
    for node in doc.iter():
        node.tag = node.tag.split("}")[-1]
    return doc


def metadata(e: ET.Element, kind: str) -> str:
    fields = e.findall("./qtimetadata/qtimetadatafield") + e.findall(
        "./itemmetadata/qtimetadata/qtimetadatafield"
    )
    values = [
        f.findtext("fieldentry") for f in fields if f.findtext("fieldlabel") == kind
    ]
    require(len(values) == 1 and values[0], "EXPORT_METADATA")
    return str(values[0])


def formula(i: ET.Element, q: Row) -> None:
    c = i.find("./itemproc_extension/calculated")
    require(c is not None, "SAVED_FORMULA_REQUIRED")
    assert c is not None
    fs = c.find("formulas")
    tol = c.find("answer_tolerance")
    require(
        fs is not None
        and len(fs.findall("formula")) == 1
        and fs.findtext("formula") == q["formula"]
        and fs.get("decimal_places") == str(q["decimals"]),
        "EXPORTED_CALCULATION",
    )
    require(
        tol is not None
        and tol.get("margin_type") == q["margin"]
        and decimal(tol.text) == decimal(q["tolerance"]),
        "EXPORTED_TOLERANCE",
    )
    vars_ = [
        {
            "name": v.get("name"),
            "min": v.findtext("min"),
            "max": v.findtext("max"),
            "scale": v.get("scale"),
        }
        for v in c.findall("./vars/var")
    ]
    cases = [
        {
            "variables": [
                {"name": v.get("name"), "value": v.text} for v in s.findall("var")
            ],
            "answer": s.findtext("answer"),
        }
        for s in c.findall("./var_sets/var_set")
    ]
    compare_cases({"variables": vars_, "answers": cases}, q, expect_weight=False)


def choices(i: ET.Element, q: Row) -> None:
    answers = i.findall("./presentation/response_lid")
    require(
        len(answers) == 1 and answers[0].get("rcardinality") == "Single",
        "EXPORTED_RESPONSE",
    )
    options = answers[0].findall("render_choice/response_label")
    texts = {x.get("ident"): plain(x.findtext("material/mattext")) for x in options}
    require(
        len(options) == len(texts) == 4
        and None not in texts
        and sorted(texts.values()) == sorted(" ".join(s.split()) for s in q["options"]),
        "EXPORTED_CHOICES",
    )
    scored = [
        c
        for c in i.findall("resprocessing/respcondition")
        if c.find("setvar") is not None and decimal(c.findtext("setvar")) != 0
    ]
    require(
        len(scored) == 1 and decimal(scored[0].findtext("setvar")) == 100,
        "EXPORTED_SCORING",
    )
    key = scored[0].findall("conditionvar/varequal")
    require(
        len(key) == 1
        and key[0].get("respident") == answers[0].get("ident")
        and texts.get(key[0].text)
        == " ".join(q["options"]["ABCD".index(q["key"])].split()),
        "EXPORTED_KEY",
    )


def pool(b: ET.Element, u: Row, kind: str) -> list[str]:
    require(
        b.get("canvas_item_bank") == "true"
        and metadata(b, "bank_title") == u["banks"][kind],
        "EXPORTED_BANK",
    )
    expected = {q["id"]: q for q in u["items"] if q["id"] in u["pool"][kind]}
    ids: list[str] = []
    seen = set()
    for i in b.findall(".//item"):
        key = i.get("title", "").split(" ")[-1]
        require(
            key in expected and i.get("ident") and i.get("ident") not in seen,
            "EXPORTED_ITEM",
        )
        seen.add(i.get("ident"))
        ids.append(key)
        q = expected.pop(key)
        require(
            i.get("title") == f"LI {q['li']} · {key}"
            and not i.findall(".//itemfeedback"),
            "EXPORTED_ITEM_METADATA",
        )
        req = "multiple_choice_question" if kind == "mc" else "calculated_question"
        require(metadata(i, "question_type") == req, "EXPORTED_TYPE")
        stem = " ".join(
            [q["stem"]] + [q[k] for k in ("instruction", "context") if q.get(k)]
        )
        require(
            plain(i.findtext("presentation/material/mattext"))
            == " ".join(stem.split()),
            "EXPORTED_STEM",
        )
        if kind == "mc":
            choices(i, q)
        else:
            formula(i, q)
    require(not expected and len(ids) == len(u["pool"][kind]), "MISSING_EXPORTED_ITEMS")
    return sorted(ids)


def saved(z: ZipFile, a: ET.Element, u: Row, banks: dict[str, ET.Element]) -> Row:
    ref = a.get("ident", "")
    require(re.fullmatch("[a-zA-Z0-9_-]{1,120}", ref), "EXPORTED_QUIZ_ID")
    doc = document(z, ref + "/assessment_meta.xml")
    expected = {
        "title": u["quiz"]["name"],
        "assignment/quiz_identifierref": ref,
        "assignment/workflow_state": "unpublished",
        "available": "false",
        "assignment/post_to_sis": "false",
        "allowed_attempts": "-1",
        "calculator_type": "scientific",
        "scoring_policy": "keep_highest",
        "show_correct_answers": "false",
        "display_item_correct_answer": "false",
        "result_view_restricted": "true",
        "shuffle_questions": "true",
        "shuffle_answers": "true",
    }
    require(
        all(doc.findtext(k) == v for k, v in expected.items())
        and all(
            not doc.findtext(prefix + k)
            for prefix in ["", "assignment/"]
            for k in ["lock_at", "unlock_at", "due_at"]
        ),
        "EXPORTED_SETTINGS",
    )
    sels = a.findall(".//selection")
    require(len(sels) == 2 and not a.findall(".//item"), "EXPORTED_GROUPS")
    groups = {}
    for s in sels:
        bank_id = s.findtext("sourcebank_ref") or ""
        require(bank_id in banks, "UNLINKED_BANK")
        b = banks.pop(bank_id)
        qty = s.findtext("selection_number")
        require(
            qty in ("13", "2")
            and decimal(s.findtext("selection_extension/points_per_item")) == 2,
            "EXPORTED_DRAW",
        )
        kind = "mc" if qty == "13" else "formula"
        require(kind not in groups, "SAME_BANK_TWICE")
        groups[kind] = (pool(b, u, kind), int(str(qty)))
    # A local sampling test exercises the saved pool membership, not Canvas's attempt engine.
    rng = random.Random(u["unit"])
    observed: set[str] = set()
    draws = set()
    for _ in range(1000):
        picked = [v for kind in ["mc", "formula"] for v in rng.sample(*groups[kind])]
        require(len(picked) == len(set(picked)) == 15, "REPEATED_QUESTION")
        observed.update(picked)
        draws.add(tuple(sorted(picked)))
    require(len(draws) > 1 and len(observed) == 72, "SAMPLE_COVERAGE")
    totals = [
        decimal(doc.findtext(path))
        for path in ("points_possible", "assignment/points_possible")
    ]
    require(totals in ([30, 30], [0, 0]), "EXPORTED_TOTAL")
    return {
        "unit": u["unit"],
        "pool_items": len(observed),
        "numeric_sets": len(groups["formula"][0]) * 12,
        "simulated_draws": 1000,
        "distinct_draws": len(draws),
        "group_points": 30,
        "export_header_points": int(totals[0]),
        "header_matches_live": totals[0] == 30,
        "correct_answers_hidden": True,
    }


def compare(p: Profile, path: Path) -> list[Row]:
    # The caller verifies the private package hash and member limits before opening it.
    banks: dict[str, ET.Element] = {}
    quizzes: dict[str, ET.Element] = {}
    with ZipFile(path) as z:
        names = [n for n in z.namelist() if n.endswith(".xml.qti")]
        require(len(names) == len(p.units) * 3, "EXPORTED_RESOURCES")
        for name in names:
            root = document(z, name)
            b = root.find("objectbank")
            a = root.find("assessment")
            if b is not None and a is None:
                banks[b.get("ident", "")] = b
            elif a is not None and b is None:
                quizzes[a.get("title", "")] = a
        require(
            len(quizzes) == len(p.units) and len(banks) == 2 * len(quizzes),
            "EXPORTED_INVENTORY",
        )
        out = []
        for n in p.units:
            u = p.data(n)
            require(u["quiz"]["name"] in quizzes, "NO_MATCHING_EXPORTED_QUIZ")
            out.append(saved(z, quizzes.pop(u["quiz"]["name"]), u, banks))
        require(not banks and not quizzes, "UNEXPECTED_EXPORTED_CONTENT")
        return out
