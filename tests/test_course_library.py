"""Reading a Common Cartridge must never execute its HTML or expose launch URLs."""

import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from canvas_mcp.course_history import library
from canvas_mcp.course_history.cartridge import verify
from canvas_mcp.course_history.journal import Hold
from canvas_mcp.mirror.core import ORIGIN


def package(path: Path, course_id="42"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "imsmanifest.xml",
            '<manifest xmlns="urn:test"><resources><resource identifier="a1" type="webcontent" href="a1/test.html"/></resources></manifest>',
        )
        z.writestr(
            "course_settings/context.xml",
            f"<context_info><course_id>{course_id}</course_id><course_name>Chem</course_name><canvas_domain>{urlsplit(ORIGIN).hostname}</canvas_domain></context_info>",
        )
        z.writestr(
            "course_settings/course_settings.xml",
            "<course><title>Chem</title><course_code>A2</course_code></course>",
        )
        z.writestr(
            "course_settings/module_meta.xml",
            """<modules><module identifier="m1"><title>Matter</title><position>1</position><items><item><title>Mass</title><identifierref>a1</identifierref><content_type>Assignment</content_type></item><item><title>Reference</title><content_type>ExternalUrl</content_type><url>https://example.test/?verifier=DONOTCOPY</url></item></items></module></modules>""",
        )
        z.writestr(
            "a1/assignment_settings.xml",
            """<assignment identifier="a1"><title>Mass</title><points_possible>15.0</points_possible><external_tool_url>https://example.test/?verifier=DONOTCOPY</external_tool_url><assignment_overrides><student>DO_NOT_INDEX</student></assignment_overrides></assignment>""",
        )
        z.writestr(
            "a1/test.html",
            """<html><head><title>Mass</title><script>DO_NOT_INDEX</script></head><body><p>Compare <b>two</b> models.</p><a href="https://example.test/?verifier=DONOTCOPY">Use the chart</a><iframe src="https://example.test"></iframe><p>https://example.test/?verifier=DONOTCOPY</p></body></html>""",
        )
        z.writestr(
            "q1/assessment_meta.xml",
            "<quiz identifier='q1'><title>Unit quiz</title><points_possible>10</points_possible></quiz>",
        )
        z.writestr(
            "q1/assessment_qti.xml",
            "<assessment><answer>DO_NOT_INDEX</answer></assessment>",
        )
        z.writestr(
            "wiki_content/p.html",
            "<html><head><title>Reading list</title></head><body>Read chapter 3.</body></html>",
        )
        z.writestr("web_resources/file.bin", b"DO_NOT_INDEX")
        z.writestr("web_resources/assignment_settings.xml", b"DO_NOT_INDEX")


def test_text_index_limits_inputs_and_preserves_module_and_points(tmp_path):
    p = tmp_path / "sample.imscc"
    package(p)
    result = library.read_package(p, {"id": "42", "name": "Chem", "code": "A2"})
    assert result["modules"] == ["Matter"]
    row = next(r for r in result["items"] if r["kind"] == "Assignment")
    assert row["module"] == "Matter"
    assert row["title"] == "Mass" and row["points"] == "15"
    assert "Compare two models." in row["text"] and "Use the chart" in row["text"]
    assert {"Page", "Link", "Quiz", "Assignment"} <= {
        r["kind"] for r in result["items"]
    }
    assert not any(
        v in json.dumps(result)
        for v in ("DO_NOT_INDEX", "DONOTCOPY", "https://example", "<script>")
    )


@pytest.mark.parametrize(
    "field,value", [("id", "43"), ("name", "Other"), ("code", "B2")]
)
def test_refuse_different_course_even_for_valid_zip(tmp_path, field, value):
    p = tmp_path / "archive.imscc"
    package(p)
    assert verify(p)["resources"] == 1
    with pytest.raises(Hold, match="IDENTITY"):
        library.read_package(
            p, {"id": "42", "name": "Chem", "code": "A2", field: value}
        )


def test_script_boundary_and_network_policy():
    html = library.render(
        {"courses": [{"title": "</script><img src=x onerror=boom()>"}]}
    )
    assert "</script><img" not in html
    assert "connect-src 'none'" in html
    assert "innerHTML" not in html


def test_offline_catalog_validates_both_packaged_and_local_copies(tmp_path):
    from canvas_mcp.course_history import bundle, labels
    from canvas_mcp.course_history.api import project
    from canvas_mcp.course_history.journal import Run, save
    from canvas_mcp.mirror.core import encoded, sha
    from tests.test_course_history import course

    with Run(tmp_path) as run:
        before = project(course(id=42, original_name="Chem", course_code="A2"))
        job = labels.item(
            before,
            {"label": "none", "title": "S23 · Chemistry · Teacher", "archive": True},
        )
        digest = sha(encoded(job))
        plan = {"actor": "self", "jobs": {"42": job}}
        base = tmp_path / "courses" / "42"
        save(
            base / "export-intent.json",
            {"job": digest, "before": before, "actor": "self"},
        )
        save(
            base / "export-accepted.json", {"job": digest, "id": "88", "actor": "self"}
        )
        pkg = base / "course.imscc"
        package(pkg)
        facts = verify(pkg)
        source = {"job": digest, "export": "88", "size": facts["size"], "file": "62"}
        save(base / "attachment.json", source)
        save(base / "transfer.json", {**source, "sha256": facts["sha256"]})
        save(
            base / "verified.json",
            {**source, "package": facts, "verified_at": "2026-12-31T12:00:00+00:00"},
        )
        outcome = bundle.build(run, plan)
        assert outcome["courses"] == 1
        assert outcome["items"] == 4
        assert (tmp_path / "index.html").is_file()
        assert "courses/42/course.imscc" in (tmp_path / "index.html").read_text(
            encoding="utf-8"
        )
        with zipfile.ZipFile(tmp_path / "Teaching archive.zip") as z:
            entries = z.namelist()
            assert "index.html" in entries
            assert not any(p.endswith("intent.json") for p in entries)
            title = next(f for f in entries if f.endswith(".imscc"))
            assert "S23" in title and z.read(title) == pkg.read_bytes()
            assert title in z.read("index.html").decode()
        assert bundle.check(run, plan)["courses"] == 1
        assert bundle.build(run, plan) == outcome
        with pytest.raises(Hold, match="UNBOUND_ARCHIVE"):
            bundle.check(run, {**plan, "actor": "other"})
        original = (tmp_path / "index.html").read_bytes()
        (tmp_path / "index.html").write_text("changed", encoding="utf-8")
        with pytest.raises(Hold):
            bundle.check(run, plan)
        with pytest.raises(Hold):
            bundle.build(run, plan)
        assert (tmp_path / "index.html").read_bytes() == b"changed"
        (tmp_path / "index.html").write_bytes(original)
        with zipfile.ZipFile(tmp_path / "Teaching archive.zip", "a") as archive:
            archive.writestr("extra.txt", "unexpected")
        with pytest.raises(Hold, match="BUNDLE_MEMBERS_CHANGED"):
            bundle.check(run, plan)
        pkg.write_bytes(b"not valid")
        with pytest.raises(Hold, match="PACKAGE_DIGEST_MISMATCH"):
            bundle.check(run, plan)
