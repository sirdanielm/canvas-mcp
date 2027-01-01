"""Build an offline teaching reference from verified Canvas packages only."""

from __future__ import annotations

import json
import re
import zipfile
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from ..mirror.core import ORIGIN
from .api import Row
from .cartridge import MAX_XML, xml
from .journal import require

# Strip URI text as well as discarding attributes. Never follow an LTI or file link.
PRIVATE = re.compile(
    r"(?i)(?:(?:https?|ftp|file|data|javascript)://|www\.|\$(?:CANVAS|IMS-CC)[^\s]*)\S*"
    r"|\S{1,254}@[\w.-]{1,254}\.\w{2,63}|\b(?:verifier|access_token|signature|token|password)\s*[:=]\s*\S+"
    r"|\b\d{8,}\b"
)
RESTRICTED = re.compile(
    r"(?i)\b(?:answer key|answers only|key only|class roster|student list|passwords?|access codes?)\b"
)


def clean(text: str, limit: int = 100000) -> str:
    text = PRIVATE.sub("[reference]", text)
    return "\n".join(
        " ".join(line.split()) for line in text.splitlines() if line.strip()
    )[:limit]


class Plain(HTMLParser):
    """Keep visible text, title and the Canvas page reference. Discard markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.ref = ""
        self.in_title = False
        self.omit = 0
        self.body: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta" and dict(attrs).get("name") == "identifier":
            self.ref = dict(attrs).get("content") or ""
        if tag == "title":
            self.in_title = True
        if tag in {
            "style",
            "script",
            "iframe",
            "object",
            "noscript",
            "svg",
            "template",
        }:
            self.omit += 1
        if tag in {"p", "h1", "h2", "h3", "h4", "li", "div", "br", "tr", "hr"}:
            self.body.append("\n")
        if tag in {"th", "td"}:
            self.body.append("  ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in {
            "style",
            "script",
            "iframe",
            "object",
            "noscript",
            "svg",
            "template",
        }:
            self.omit = max(0, self.omit - 1)
        if tag in {"p", "h1", "h2", "h3", "h4", "li", "div", "tr"}:
            self.body.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.omit:
            if self.in_title:
                self.title += data
            else:
                self.body.append(data)


def plain(data: str) -> Plain:
    page = Plain()
    page.feed(data)
    page.close()
    return page


def value(node: ET.Element, name: str) -> str:
    return (node.findtext("{*}" + name) or "").strip()


def read_xml(z: zipfile.ZipFile, path: str) -> ET.Element:
    require(z.getinfo(path).file_size <= MAX_XML, "XML_LIMIT")
    return xml(z.read(path))


def read_page(z: zipfile.ZipFile, path: str) -> Plain:
    require(z.getinfo(path).file_size <= MAX_XML, "HTML_LIMIT")
    return plain(z.read(path).decode("utf-8-sig", errors="replace"))


def verify_identity(z: zipfile.ZipFile, expected: Row) -> None:
    context = read_xml(z, "course_settings/context.xml")
    settings = read_xml(z, "course_settings/course_settings.xml")
    require(
        value(context, "course_id") == expected["id"]
        and value(context, "canvas_domain") == urlsplit(ORIGIN).hostname
        and value(context, "course_name") == expected["name"].strip()
        and value(settings, "title") == expected["name"].strip()
        and value(settings, "course_code") == expected["code"].strip(),
        "PACKAGE_IDENTITY_MISMATCH",
    )


def read_package(path: Path, expected: Row) -> Row:
    """Use only declared course-level surfaces. No discussion replies, QTI answers or overrides."""
    with zipfile.ZipFile(path) as z:
        verify_identity(z, expected)
        names = set(z.namelist())
        records: list[Row] = []
        positions: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
        modules = []
        if "course_settings/module_meta.xml" in names:
            for i, mod in enumerate(
                read_xml(z, "course_settings/module_meta.xml").findall("{*}module")
            ):
                name = clean(value(mod, "title"), 300)
                modules.append(name)
                for j, entry in enumerate(mod.findall("./{*}items/{*}item")):
                    link = value(entry, "identifierref")
                    if link:
                        positions[link].append((i, j, name))
                    if value(entry, "content_type") in (
                        "ExternalUrl",
                        "ContextExternalTool",
                        "ExternalTool",
                    ):
                        records.append(
                            {
                                "title": clean(value(entry, "title"), 300),
                                "kind": "Link",
                                "module": name,
                                "order": [i, j],
                                "points": "",
                                "text": "",
                            }
                        )

        def add(
            kind: str, ref: str, title: str, body: str = "", points: str = ""
        ) -> None:
            found = positions.get(ref) or [(len(modules), 0, "")]
            points = points.removesuffix(".0")
            displayed = clean(title, 300) or "Untitled " + kind.lower()
            records.append(
                {
                    "kind": kind,
                    "title": displayed,
                    "module": " / ".join(dict.fromkeys(p[2] for p in found)),
                    "order": list(found[0][:2]),
                    "points": points
                    if re.fullmatch(r"\d{1,6}(\.\d+)?", points)
                    else "",
                    "text": clean(body) if not RESTRICTED.search(displayed) else "",
                }
            )

        by_folder: dict[str, list[str]] = defaultdict(list)
        for n in names:
            if n.count("/") == 1 and n.endswith(".html"):
                by_folder[n.split("/")[0]].append(n)
        for n in sorted(names):
            if n.count("/") != 1:
                continue
            folder, leaf = n.split("/")
            content_folder = folder not in {
                "web_resources",
                "course_settings",
                "wiki_content",
            }
            if content_folder and leaf == "assignment_settings.xml":
                assignment = read_xml(z, n)
                content = by_folder[folder]
                body = (
                    "".join(read_page(z, content[0]).body) if len(content) == 1 else ""
                )
                add(
                    "Assignment",
                    assignment.get("identifier") or folder,
                    value(assignment, "title"),
                    body,
                    value(assignment, "points_possible"),
                )
            elif content_folder and leaf == "assessment_meta.xml":
                assessment = read_xml(z, n)
                add(
                    "Quiz",
                    assessment.get("identifier") or folder,
                    value(assessment, "title"),
                    "",
                    value(assessment, "points_possible"),
                )
            elif folder == "wiki_content" and leaf.endswith(".html"):
                page = read_page(z, n)
                add("Page", page.ref, page.title, "".join(page.body))
            elif n == "course_settings/rubrics.xml":
                for rubric in read_xml(z, n).findall("{*}rubric"):
                    criteria = [
                        value(c, "description")
                        for c in rubric.findall("./{*}criteria/{*}criterion")
                    ]
                    add(
                        "Rubric",
                        "",
                        value(rubric, "title"),
                        "\n".join(criteria),
                        value(rubric, "points_possible"),
                    )
        records.sort(key=lambda r: (r["order"], r["kind"], r["title"].casefold()))
        return {
            "modules": modules,
            "items": records,
            "counts": dict(Counter(r["kind"] for r in records)),
        }


def render(data: Row) -> str:
    payload = (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    template = Path(__file__).with_name("library.html").read_text(encoding="utf8")
    require(template.count("{{COURSE_LIBRARY}}") == 1, "TEMPLATE_ERROR")
    return template.replace("{{COURSE_LIBRARY}}", payload)
