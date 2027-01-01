"""Assemble and independently validate a portable, offline course library."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import IO

from ..mirror.core import ORIGIN, encoded, now, private_write_bytes, sha
from . import cartridge, labels, library
from .api import Row, numeric
from .journal import Hold, Run, load, require, save

ARCHIVE = "Teaching archive.zip"
RECEIPT = "library-receipt.json"


def _course(root: Path, cid: str, job: Row, actor: str) -> Row:
    base = root / "courses" / numeric(cid)
    package = base / "course.imscc"
    facts = cartridge.verified(base, job, actor)
    course = load(base / "export-intent.json")["before"]
    title = job["title"]
    tag = labels.TAG.match(title)
    term = tag[1] if tag else "Reference"
    filename = re.sub(r"[^A-Za-z0-9 ._()-]+", "-", title).strip(" .")
    if not tag:
        filename = "Reference - " + filename
    return {
        "title": title,
        "term": term,
        "subject": title.split(" · ")[1] if tag else "Reference",
        "code": course["code"],
        "official": course["name"],
        "canvas": ORIGIN + "/courses/" + cid,
        "package": package.relative_to(root).as_posix(),
        "filename": filename + ".imscc",
        "date": load(base / "verified.json")["verified_at"][:10],
        **facts,
        **library.read_package(package, course),
    }


def _sort(row: Row) -> tuple[int, bool, str]:
    term = row["term"]
    year = -int(term[1:]) if term != "Reference" else 1
    return year, term.startswith("S"), row["title"].casefold()


def catalog(root: Path, plan: Row) -> Row:
    courses = sorted(
        (
            _course(root, cid, j, plan["actor"])
            for cid, j in plan["jobs"].items()
            if j["archive"]
        ),
        key=_sort,
    )
    require(courses, "NO_EXPORTS_SELECTED")
    names = Counter(c["filename"].casefold() for c in courses)
    for index, row in enumerate(courses, 1):
        if names[row["filename"].casefold()] > 1:
            row["filename"] = f"{row['filename'][:-6]} ({index}).imscc"
    require(
        len({c["filename"].casefold() for c in courses}) == len(courses),
        "DUPLICATE_FILENAME",
    )
    return {"schema": 1, "date": max(c["date"] for c in courses), "courses": courses}


def _pages(data: Row) -> dict[str, bytes]:
    return {"index.html": library.render(data).encode(), "catalog.json": encoded(data)}


def _portable(data: Row) -> dict[str, bytes]:
    courses = [{**c, "package": "Packages/" + c["filename"]} for c in data["courses"]]
    pages = _pages({**data, "courses": courses})
    hashes = {c["package"]: c["sha256"] for c in courses}
    hashes.update({name: sha(body) for name, body in pages.items()})
    pages["SHA256SUMS.txt"] = "".join(f"{v}  {k}\n" for k, v in hashes.items()).encode()
    return pages


def _digest(stream: IO[bytes]) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024**2), b""):
        digest.update(block)
    return digest.hexdigest()


def _file(path: Path) -> str:
    require(
        path.is_file() and path.absolute() == path.resolve(), "INVALID_LIBRARY_FILE"
    )
    with path.open("rb") as stream:
        return _digest(stream)


def _verify_zip(path: Path, data: Row, pages: dict[str, bytes]) -> None:
    expected = {name: (len(body), sha(body)) for name, body in pages.items()}
    expected.update(
        {"Packages/" + c["filename"]: (c["size"], c["sha256"]) for c in data["courses"]}
    )
    require(
        path.is_file() and path.absolute() == path.resolve(), "INVALID_LIBRARY_FILE"
    )
    try:
        with zipfile.ZipFile(path) as archive:
            require(
                sorted(archive.namelist()) == sorted(expected), "BUNDLE_MEMBERS_CHANGED"
            )
            for name, (size, digest) in expected.items():
                require(archive.getinfo(name).file_size == size, "BUNDLE_SIZE_CHANGED")
                with archive.open(name) as stream:
                    require(_digest(stream) == digest, "BUNDLE_MEMBER_CHANGED")
    except (zipfile.BadZipFile, RuntimeError, EOFError, ValueError) as exc:
        raise Hold("INVALID_BUNDLE") from exc


def _publish(run: Run, data: Row, pages: dict[str, bytes]) -> None:
    target = run.root / ARCHIVE
    if not target.exists():
        staging = run.root / ("." + run.sequence + ".part")
        with staging.open("xb") as dst:
            os.fchmod(dst.fileno(), 0o600)
            with zipfile.ZipFile(dst, "w") as archive:
                for name, body in pages.items():
                    archive.writestr(name, body, compress_type=zipfile.ZIP_DEFLATED)
                for row in data["courses"]:
                    archive.write(
                        run.root / row["package"], "Packages/" + row["filename"]
                    )
            dst.flush()
            os.fsync(dst.fileno())
        _verify_zip(staging, data, pages)
        os.link(staging, target)
        staging.unlink()
    else:
        _verify_zip(target, data, pages)


def _process(run: Run, plan: Row, *, create: bool) -> Row:
    with run.stage("build_library" if create else "verify_library") as event:
        receipt = run.root / RECEIPT
        existing = receipt.exists()
        require(create or existing, "LIBRARY_NOT_BUILT")
        data = catalog(run.root, plan)
        local = _pages(data)
        portable = _portable(data)
        files = {}
        for name, body in local.items():
            path = run.root / name
            if create and not existing and not path.exists():
                private_write_bytes(path, body)
            files[name] = _file(path)
            require(files[name] == sha(body), "LIBRARY_PAGE_CHANGED")
        archive = run.root / ARCHIVE
        if create and not existing:
            _publish(run, data, portable)
        else:
            _verify_zip(archive, data, portable)
        files[ARCHIVE] = _file(archive)
        courses = data["courses"]
        counts = {
            "courses": len(courses),
            "items": sum(len(c["items"]) for c in courses),
            "bytes": sum(c["size"] for c in courses),
            "files": sum(c["files"] for c in courses),
            "modules": sum(len(c["modules"]) for c in courses),
        }
        expected = {
            "schema": 1,
            "plan": sha(encoded(plan)),
            "outputs": files,
            "counts": counts,
        }
        if create and not existing:
            save(receipt, {"verified_at": now(), "result": expected})
        require(load(receipt)["result"] == expected, "LIBRARY_RECEIPT_MISMATCH")
        event.finish(
            "SKIPPED" if create and existing else "COMPLETE", "VERIFIED", counts
        )
        return {"status": "VERIFIED", **counts, "sha256": files[ARCHIVE]}


def build(run: Run, plan: Row) -> Row:
    return _process(run, plan, create=True)


def check(run: Run, plan: Row) -> Row:
    return _process(run, plan, create=False)
