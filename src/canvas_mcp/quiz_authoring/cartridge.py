"""Narrow Canvas cartridges. No archive, HTML, quiz metadata or external IDs from a caller."""

from __future__ import annotations

import html
import io
import re
import uuid
import zipfile
from xml.etree import ElementTree as ET

from ..course_history.journal import require
from .profile import Row

QNS = "http://www.imsglobal.org/xsd/ims_qtiasiv1p2"
CCNS = "http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1"
CNS = "http://canvas.instructure.com/xsd/cccv1p0"
RAW = "associatedcontent/imscc_xmlv1p1/learning-application-resource"


def xid(*parts: object) -> str:
    return "g" + uuid.uuid5(uuid.NAMESPACE_URL, "/".join(map(str, parts))).hex


def sub(p: ET.Element, tag: str, txt: object = None, **attrs: str) -> ET.Element:
    child = ET.SubElement(p, tag, attrs)
    if txt is not None:
        child.text = str(txt)
    return child


def xml(n: ET.Element) -> bytes:
    ET.indent(n, space="  ")
    return bytes(ET.tostring(n, encoding="utf-8", xml_declaration=True))


def meta(parent: ET.Element, fields: dict[str, str]) -> None:
    row = sub(parent, "qtimetadata")
    for label, value in fields.items():
        field = sub(row, "qtimetadatafield")
        sub(field, "fieldlabel", label)
        sub(field, "fieldentry", value)


def paragraph(t: str) -> str:
    require(
        type(t) is str
        and 0 < len(t) <= 3600
        and t.strip()
        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|https?://|file://", t, re.I),
        "INVALID_STUDENT_TEXT",
    )
    return "<p>" + html.escape(t, quote=False) + "</p>"


def content(parent: ET.Element, text: str) -> None:
    sub(sub(parent, "material"), "mattext", text, texttype="text/html")


def number(v: str) -> str:
    require(re.fullmatch(r"-?\d{1,10}(?:\.\d{1,6})?", v), "INVALID_DECIMAL")
    return v


def calculation(item: ET.Element, q: Row, tag: str) -> None:
    calc = sub(sub(item, "itemproc_extension"), "calculated")
    require(
        q["margin"] == "absolute"
        and q["decimals"] in (0, 1, 2)
        and q["tolerance"] == ["0", "0.05", "0.005"][q["decimals"]],
        "FORMULA_PRECISION",
    )
    sub(calc, "answer_tolerance", number(q["tolerance"]), margin_type="absolute")
    variables = q["variables"]
    names = [v["name"] for v in variables]
    require(
        names in (["a"], ["a", "b"])
        and set(re.findall(r"\x60(\w+)\x60", q["stem"])) == set(names)
        and re.fullmatch(r"[ab0-9.+\-*/()^]{1,64}", q["formula"])
        and set(re.findall("[ab]", q["formula"])) == set(names),
        "FORMULA_INPUTS",
    )
    fs = sub(
        calc, "formulas", decimal_places=str(q["decimals"]), scientific_notation="false"
    )
    sub(fs, "formula", q["formula"])
    vs = sub(calc, "vars")
    for v in variables:
        require(type(v["scale"]) is int and 0 <= v["scale"] <= 4, "INVALID_SCALE")
        node = sub(vs, "var", name=v["name"], scale=str(v["scale"]))
        sub(node, "min", number(v["low"]))
        sub(node, "max", number(v["high"]))
    sets = sub(calc, "var_sets")
    require(len(q["sets"]) == 12, "SET_COUNT")
    for j, case in enumerate(q["sets"]):
        line = sub(sets, "var_set", ident=xid(tag, q["id"], "set", j)[1:])
        require(set(case["values"]) == set(names), "VALUE_BINDING")
        for v in variables:
            val = number(case["values"][v["name"]])
            require(float(v["low"]) <= float(val) <= float(v["high"]), "VALUE_RANGE")
            sub(line, "var", val, name=v["name"])
        sub(line, "answer", number(case["answer"]))


def make_item(q: Row, tag: str, *, classic: bool) -> ET.Element:
    kind = q["kind"]
    ident = q["id"]
    types = {
        "mc": "multiple_choice_question",
        "formula": "calculated_question",
        "written": "essay_question",
    }
    require(
        kind in types
        and re.fullmatch(r"[A-Za-z0-9-]{1,36}", ident)
        and re.fullmatch(r"\d+\.\d+", q["li"]),
        "BAD_ITEM_ID",
    )
    item = ET.Element(
        "item", ident=xid(tag, ident, "item"), title=f"LI {q['li']} · {ident}"
    )
    choices = (
        [str(uuid.UUID(hex=xid(tag, ident, "choice", j)[1:])) for j in range(4)]
        if kind == "mc"
        else []
    )
    meta(
        sub(item, "itemmetadata"),
        {
            "question_type": types[kind],
            "points_possible": "4.0" if kind == "written" else "2.0",
            "original_answer_ids": ",".join(choices),
            "assessment_question_identifierref": xid(tag, ident, "ref"),
            "calculator_type": "scientific" if kind == "formula" else "none",
        },
    )
    view = sub(item, "presentation")
    stem = q["stem"]
    if classic and kind == "formula":
        stem = re.sub(r"\x60([ab])\x60", r"[\1]", stem)
    body = paragraph(stem)
    if kind == "formula":
        body += paragraph(q["instruction"])
    if q.get("context"):
        body += paragraph(q["context"])
    content(view, body)
    if kind == "mc":
        require(
            len(q["options"]) == len(set(q["options"])) == 4
            and q["key"] in list("ABCD"),
            "MC_OPTIONS",
        )
        render = sub(
            sub(view, "response_lid", ident="response1", rcardinality="Single"),
            "render_choice",
            shuffle="Yes",
        )
        for key, text in zip(choices, q["options"], strict=True):
            content(sub(render, "response_label", ident=key), paragraph(text))
    else:
        response = sub(view, "response_str", ident="response1", rcardinality="Single")
        if kind == "written":
            sub(
                sub(response, "render_fib"),
                "response_label",
                ident="answer1",
                rshuffle="No",
            )
        else:
            sub(
                sub(response, "render_fib", fibtype="Decimal"),
                "response_label",
                ident="answer1",
            )
    score = sub(item, "resprocessing")
    sub(
        sub(score, "outcomes"),
        "decvar",
        maxvalue="100",
        minvalue="0",
        varname="SCORE",
        vartype="Decimal",
    )
    condition = sub(score, "respcondition", **{"continue": "No"})
    test = sub(condition, "conditionvar")
    if kind == "mc":
        sub(test, "varequal", choices["ABCD".index(q["key"])], respident="response1")
        sub(condition, "setvar", "100", action="Set", varname="SCORE")
    elif kind == "written":
        sub(test, "other")
    else:
        sub(test, "unanswered", respident="response1")
        sub(condition, "setvar", "0", action="Set", varname="SCORE")
        calculation(item, q, tag)
    return item


def banks(unit: Row, part: str) -> dict[str, list[Row]]:
    require(part in ("common", "review"), "INVALID_PART")
    records = unit["items"]
    index = {q["id"]: q for q in records}
    require(
        len(index) == len(records)
        and 72 < len(records) <= 600
        and all(
            q["li"].startswith(str(unit["unit"]) + ".")
            and q["id"].startswith(f"U{unit['unit']}-")
            for q in records
        ),
        "BANK_ITEM_SCOPE",
    )
    result: dict[str, list[Row]] = {}
    for kind, size in (("mc", 60), ("formula", 12)):
        ids = unit["pool"][kind]
        require(
            len(set(ids)) == len(ids) == size
            and all(index[x]["kind"] == kind for x in ids),
            "DRAW_POOL",
        )
        label = unit["banks"][kind]
        require(
            re.fullmatch(r"[\w ·()\-]{1,90}", label)
            and f"Unit {unit['unit']} " in label,
            "BANK_LABEL",
        )
        result[label] = [index[x] for x in ids]
    require(len(result) == 2, "BANK_LABEL_COLLISION")
    if part == "common":
        return {common_name(unit): list(records)}
    return result


def common_name(unit: Row) -> str:
    return str(unit["banks"]["mc"]).split(" Review ·")[0] + " · Core common bank"


def meta_file(unit: Row, key: str) -> bytes:
    title = unit["quiz"]["name"]
    doc = ET.Element("quiz", xmlns=CNS, identifier=key)
    sub(doc, "title", title)
    sub(doc, "description", paragraph(unit["quiz"]["description"]))
    for k, v in {
        "shuffle_questions": "true",
        "shuffle_answers": "true",
        "calculator_type": "scientific",
        "scoring_policy": "keep_highest",
        "quiz_type": "assignment",
        "points_possible": "30.0",
        "show_correct_answers": "false",
        "allowed_attempts": "-1",
        "one_question_at_a_time": "false",
        "available": "false",
        "workflow_state": "unpublished",
        "published": "false",
        "only_visible_to_overrides": "false",
    }.items():
        sub(doc, k, v)
    assignment = sub(doc, "assignment", identifier=xid(key, "assignment"))
    for k, v in {
        "title": title,
        "workflow_state": "unpublished",
        "quiz_identifierref": key,
        "points_possible": "30.0",
        "grading_type": "points",
        "submission_types": "online_quiz",
        "published": "false",
        "post_to_sis": "false",
        "peer_reviews": "false",
        "notify_of_update": "false",
    }.items():
        sub(assignment, k, v)
    return xml(doc)


def linked_quiz(
    unit: Row,
    tag: str,
    refs: dict[str, str],
    resources: ET.Element,
    files: dict[str, bytes],
) -> None:
    quiz = unit["quiz"]
    require(
        quiz["points"] == 30
        and quiz["questions"] == 15
        and re.fullmatch(r"[\w .·\-]{1,90}", quiz["name"])
        and re.search(rf"\bunit {unit['unit']}\b", quiz["name"], re.I),
        "QUIZ_TITLE_OR_SIZE",
    )
    key = xid(tag, "quiz")
    meta_id = xid(tag, "meta")
    doc = ET.Element("questestinterop", xmlns=QNS)
    a = sub(doc, "assessment", ident=key, title=quiz["name"])
    meta(a, {"cc_maxattempts": "unlimited"})
    sect = sub(a, "section", ident="root_section")
    for name, draw in zip(refs, [13, 2], strict=True):
        sec = sub(sect, "section", ident=xid(tag, name, "draw"), title=name)
        sel = sub(sub(sec, "selection_ordering"), "selection")
        sub(sel, "sourcebank_ref", refs[name])
        sub(sel, "selection_number", draw)
        sub(sub(sel, "selection_extension"), "points_per_item", "2.0")
    path = f"non_cc_assessments/{key}.xml.qti"
    files[path] = xml(doc)
    short = ET.Element("questestinterop", xmlns=QNS)
    a = sub(short, "assessment", ident=key, title=quiz["name"])
    meta(
        a,
        {
            "cc_profile": "cc.exam.v0p1",
            "qmd_assessmenttype": "Examination",
            "qmd_scoretype": "Percentage",
            "cc_maxattempts": "unlimited",
        },
    )
    sub(a, "section", ident="root_section")
    index = f"{key}/assessment_qti.xml"
    info = f"{key}/assessment_meta.xml"
    files[index] = xml(short)
    files[info] = meta_file(unit, key)
    resource = sub(
        resources,
        "resource",
        identifier=key,
        type="imsqti_xmlv1p2/imscc_xmlv1p1/assessment",
    )
    sub(resource, "file", href=index)
    sub(resource, "dependency", identifierref=meta_id)
    resource = sub(resources, "resource", identifier=meta_id, type=RAW, href=info)
    sub(resource, "file", href=info)
    sub(resource, "file", href=path)


def resource_tag(unit: Row, part: str, scope: str) -> str:
    return f"canvas-mcp/quiz-draft/v1/{scope}/{unit['unit']}/{part}"


def build(unit: Row, part: str, scope: str) -> bytes:
    """Compile a bank-only package or a quiz with exactly two bank resources."""
    tag = resource_tag(unit, part, scope)
    doc = ET.Element("manifest", xmlns=CCNS, identifier=xid(tag, "manifest"))
    metadata = sub(doc, "metadata")
    sub(metadata, "schema", "IMS Common Cartridge")
    sub(metadata, "schemaversion", "1.1.0")
    sub(doc, "organizations")
    resources = sub(doc, "resources")
    files: dict[str, bytes] = {}
    # Canvas selects its QTI-capable converter by resource href, not extension.
    # The marker is not a course settings payload.
    flag = "course_settings/canvas_export.txt"
    files[flag] = b"Canvas Common Cartridge. Assessment resources only.\n"
    sub(
        sub(resources, "resource", identifier=xid(tag, "format"), type=RAW, href=flag),
        "file",
        href=flag,
    )
    refs: dict[str, str] = {}
    for label, questions in banks(unit, part).items():
        bank = xid(tag, label)
        refs[label] = bank
        root = ET.Element("questestinterop", xmlns=QNS)
        pool = sub(root, "objectbank", ident=bank)
        if part == "review":
            pool.set("canvas_item_bank", "true")
        meta(pool, {"bank_title": label, "bank_type": "Course"})
        for q in questions:
            pool.append(make_item(q, tag, classic=part == "common"))
        path = f"non_cc_assessments/{bank}.xml.qti"
        files[path] = xml(root)
        sub(
            sub(resources, "resource", identifier=bank, type=RAW, href=path),
            "file",
            href=path,
        )
    if part == "review":
        linked_quiz(unit, tag, refs, resources, files)
    obj = io.BytesIO()
    with zipfile.ZipFile(obj, "w") as archive:
        for name, raw in {"imsmanifest.xml": xml(doc), **files}.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o100600 << 16
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED)
    return obj.getvalue()
