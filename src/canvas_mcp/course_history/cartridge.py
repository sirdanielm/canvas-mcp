"""Download only the accepted course export. Never unpack or run archive content."""

from __future__ import annotations

import asyncio
import hashlib
import stat
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

import httpx

from ..mirror.assets import _download
from ..mirror.core import GetClient, MirrorError, encoded, now, sha
from . import exports
from .api import Row, numeric
from .journal import Hold, Run, load, private_dir, require, save
from .labels import official

MAX_PACKAGE = 1024**3
MAX_EXPANDED = 4 * MAX_PACKAGE
MAX_XML = 16 * 1024**2


def xml(data: bytes) -> ET.Element:
    require(
        len(data) <= MAX_XML
        and b"\x00" not in data
        and b"<!ENTITY" not in data.upper()
        and b"<!DOCTYPE" not in data.upper(),
        "UNSUPPORTED_XML",
    )
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise Hold("BAD_XML") from exc


def verify(path: Path, expected: str | None = None) -> Row:
    require(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= MAX_PACKAGE,
        "INVALID_PACKAGE",
    )
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    require(expected is None or digest == expected, "PACKAGE_DIGEST_MISMATCH")
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            require(
                0 < len(entries) <= 50000
                and sum(m.file_size for m in entries) <= MAX_EXPANDED,
                "ZIP_LIMIT",
            )
            seen = set()
            for entry in entries:
                name = entry.filename
                require(
                    name not in seen
                    and not name.startswith(("/", "\\"))
                    and "\\" not in name
                    and ".." not in PurePosixPath(name).parts
                    and not entry.flag_bits & 1
                    and not stat.S_ISLNK(entry.external_attr >> 16),
                    "UNSAFE_ZIP",
                )
                seen.add(name)
            require(
                "imsmanifest.xml" in seen
                and archive.getinfo("imsmanifest.xml").file_size <= MAX_XML,
                "MANIFEST_REQUIRED",
            )
            require(archive.testzip() is None, "BAD_CRC")
            root = xml(archive.read("imsmanifest.xml"))
            require(
                root.tag.split("}")[-1] == "manifest"
                and root.find("{*}resources") is not None,
                "MANIFEST_REQUIRED",
            )
            return {
                "size": path.stat().st_size,
                "sha256": digest,
                "entries": len(entries),
                "resources": len(root.findall("./{*}resources/{*}resource")),
                "files": sum(
                    m.filename.startswith("web_resources/") and not m.is_dir()
                    for m in entries
                ),
            }
    except (
        zipfile.BadZipFile,
        RuntimeError,
        EOFError,
        ValueError,
        NotImplementedError,
    ) as exc:
        raise Hold("INVALID_CARTRIDGE") from exc


def verified(base: Path, job: Row, actor: str) -> Row:
    require(
        base.name == numeric(job["before"]["id"]) and job["archive"] is True,
        "UNBOUND_ARCHIVE",
    )
    intent = load(base / "export-intent.json")
    accepted = load(base / "export-accepted.json")
    receipt = load(base / "verified.json")
    attachment = load(base / "attachment.json")
    transfer = load(base / "transfer.json")
    require(
        receipt["job"] == accepted["job"] == intent["job"] == sha(encoded(job))
        and accepted["actor"] == intent["actor"] == actor
        and intent["before"] in (job["before"], official(job))
        and receipt["export"] == numeric(accepted["id"])
        and set(attachment) == {"file", "job", "export", "size"}
        and attachment["file"] == numeric(attachment["file"])
        and all(receipt[k] == transfer[k] == v for k, v in attachment.items())
        and transfer["sha256"] == receipt["package"]["sha256"]
        and receipt["size"] == receipt["package"]["size"],
        "UNBOUND_ARCHIVE",
    )
    actual = verify(base / "course.imscc", receipt["package"]["sha256"])
    require(actual == receipt["package"], "PACKAGE_CHANGED")
    return actual


async def wait_for_export(cid: str, identity: str, actor: str) -> Row:
    for delay in (0, 2, 3, 5, 8, 10, 15, 20, 25, 30, 30, 30, 30, 30, 30):
        if delay:
            await asyncio.sleep(delay)
        row = await exports.status(cid, identity, actor)
        state = row.get("workflow_state")
        if state == "exported":
            require(isinstance(row.get("attachment"), dict), "ATTACHMENT_UNAVAILABLE")
            return dict(row["attachment"])
        if state == "failed":
            raise Hold("EXPORT_FAILED")
        require(state in exports.PENDING, "UNRECOGNIZED_EXPORT_STATE")
    raise Hold("EXPORT_PENDING")


async def collect(run: Run, job: Row, actor: str, token: str, *, start: bool) -> Row:
    cid = numeric(job["before"]["id"])
    require(job["archive"] is True, "ARCHIVE_NOT_SELECTED")
    base = exports.folder(run, cid)
    private_dir(base)
    if (base / "verified.json").exists():
        with run.stage("verify", cid) as event:
            result = verified(base, job, actor)
            event.finish("SKIPPED", "VERIFIED", {"reused": 1, "bytes": result["size"]})
            return result
    identity = await exports.dispatch(run, job, actor, start=start)
    with run.stage("export_readback", cid) as event:
        file = await wait_for_export(cid, identity, actor)
        file_id = numeric(file.get("id"))
        size = file.get("size")
        if type(size) is not int or not 0 < size <= MAX_PACKAGE:
            raise Hold("PACKAGE_SIZE")
        require(isinstance(file.get("url"), str), "MISSING_DOWNLOAD")
        source = {
            "job": sha(encoded(job)),
            "export": identity,
            "file": file_id,
            "size": size,
        }
        pin = base / "attachment.json"
        if not pin.exists():
            save(pin, source)
        require(load(pin) == source, "ATTACHMENT_CHANGED")
        event.finish("COMPLETE", "VERIFIED", {"attachments": 1, "bytes": size})
    with run.stage("download", cid) as event:
        receipt = base / "transfer.json"
        target = base / "course.imscc"
        if not receipt.exists():
            require(
                not target.exists()
                and not target.is_symlink()
                and not target.with_suffix(".part").exists(),
                "RECOVER_DOWNLOAD",
            )
            client = GetClient(token)
            try:
                async with httpx.AsyncClient(
                    timeout=45, follow_redirects=False, trust_env=False
                ) as external:
                    data = await _download(
                        client, external, file, target, max_bytes=MAX_PACKAGE
                    )
                save(
                    receipt,
                    {
                        **source,
                        "sha256": data["sha256"],
                        "downloaded_at": data["downloaded_at"],
                    },
                )
            except MirrorError as exc:
                raise Hold(str(exc)) from exc
            finally:
                await client.close()
        transfer = load(receipt)
        require(all(transfer[k] == v for k, v in source.items()), "TRANSFER_MISMATCH")
        result = verify(target, transfer["sha256"])
        require(result["size"] == size, "SIZE_MISMATCH")
        save(
            base / "verified.json", {**source, "package": result, "verified_at": now()}
        )
        require(
            load(base / "verified.json")["package"] == result, "SAVED_RECEIPT_MISMATCH"
        )
        event.finish(
            "COMPLETE",
            "VERIFIED",
            {"bytes": size, "packages": 1, "resources": result["resources"]},
        )
        return result


async def archive(
    run: Run, jobs: dict[str, Row], actor: str, token: str, *, start: bool
) -> Row:
    counts: dict[str, int] = {"verified": 0, "held": 0, "bytes": 0}
    for cid, job in jobs.items():
        if not job["archive"]:
            continue
        try:
            result = await collect(run, job, actor, token, start=start)
            counts["verified"] += 1
            counts["bytes"] += result["size"]
        except Hold as exc:
            counts["held"] += 1
            counts[exc.code] = counts.get(exc.code, 0) + 1
            save(
                exports.folder(run, cid) / "holds" / (run.sequence + ".json"),
                {"at": now(), "reason": exc.code, "uncertain": exc.uncertain},
            )
    return counts
