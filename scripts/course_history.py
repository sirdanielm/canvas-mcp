"""Private Canvas teaching history. No write is enabled by default."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from canvas_mcp.course_history.journal import Run

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"


async def execute(args: argparse.Namespace, run: Run) -> dict[str, Any]:
    from canvas_mcp.course_history import api, labels, nicknames
    from canvas_mcp.course_history.journal import Hold, load, require, save
    from canvas_mcp.mirror.core import ORIGIN, encoded, now, sha

    source_path = run.root / "inventory.json"
    if args.command == "preview-nicknames":
        return nicknames.preview(run, load(source_path), load(args.selection))
    if args.command == "preview":
        with run.stage("preview") as event:
            plan = labels.plan(load(source_path), load(args.selection))
            digest = sha(encoded(plan))
            target = run.root / "plans" / (digest + ".json")
            if not target.exists():
                save(target, plan)
            verified = labels.check_plan(run.root, load(source_path), digest)
            jobs = list(verified["jobs"].values())
            counts = {
                key: sum(j["label"] == key for j in jobs) for key in ("course", "none")
            }
            counts["archive"] = sum(j["archive"] for j in jobs)
            event.finish("COMPLETE", "VERIFIED", counts)
            return {"status": "PREVIEW_ONLY", "sha256": digest, **counts}

    if args.command in ("build", "verify"):
        from canvas_mcp.course_history import bundle

        plan = labels.check_plan(run.root, load(source_path), args.plan_sha256)
        return (bundle.build if args.command == "build" else bundle.check)(run, plan)

    from sdm_canvas_launcher import SERVICE, keychain, read_connection

    from canvas_mcp.core.credentials import (
        RequestCredentials,
        clear_request_credentials,
        set_request_credentials,
    )

    require(read_connection() == ORIGIN, "ORIGIN_MISMATCH")
    token = keychain().get_password(SERVICE, ORIGIN)
    require(token and not any(c.isspace() for c in token), "CONNECTION_REQUIRED")
    set_request_credentials(RequestCredentials(token, ORIGIN + "/api/v1"))
    try:
        with run.stage(
            "inventory" if args.command == "inventory" else "account"
        ) as event:
            account = await api.actor()
            if args.command == "inventory":
                require(not source_path.exists(), "INVENTORY_EXISTS")
                held: dict[str, str] = {}
                rows = await api.inventory(held=held)
                snapshot = {
                    "schema": 1,
                    "actor": account,
                    "origin": ORIGIN,
                    "observed": now(),
                    "courses": rows,
                    "held": held,
                }
                save(source_path, snapshot)
                require(load(source_path) == snapshot, "INVENTORY_READBACK_FAILED")
                counts = {"courses": len(rows), "held": len(held)}
                if held:
                    event.reason = "COURSE_PROJECTION_HELD"
                event.finish("HELD" if held else "COMPLETE", "VERIFIED", counts)
                return {"status": "HELD" if held else "VERIFIED", **counts}
            source = load(source_path)
            require(
                source["actor"] == account and source["origin"] == ORIGIN,
                "ACCOUNT_MISMATCH",
            )
            event.finish("COMPLETE", "VERIFIED", {"matched": 1})
        if args.command == "sections":
            return await api.inspect_sections(run, source, args.ids)
        if args.command == "list-nicknames":
            return await nicknames.survey(run, source)
        if args.command == "inspect":
            summary = {}
            for cid in args.ids:
                require(cid in source["courses"], "NOT_IN_INVENTORY")
                try:
                    with run.stage("inspect", cid) as event:
                        details = await api.personal_details(cid)
                        rights = await api.permissions(cid)
                        path = (
                            run.root
                            / "observations"
                            / run.sequence
                            / (api.numeric(cid) + ".json")
                        )
                        if not path.exists():
                            save(
                                path,
                                {"course": details, "permissions": rights, "at": now()},
                            )
                        event.finish("COMPLETE", "VERIFIED", {"courses": 1})
                    summary[cid] = rights
                except Hold as exc:
                    summary[cid] = exc.code
            return {
                "inspected": len(summary),
                "held": sum(type(x) is str for x in summary.values()),
            }
        checker = (
            nicknames.checked
            if args.command in ("set-nicknames", "audit-nicknames")
            else labels.check_plan
        )
        plan = checker(run.root, source, args.plan_sha256)
        jobs = plan["jobs"]
        if args.ids:
            require(
                len(set(args.ids)) == len(args.ids) and set(args.ids) <= jobs.keys(),
                "INVALID_SUBSET",
            )
            jobs = {cid: jobs[cid] for cid in args.ids}
        if args.command == "apply":
            return await labels.apply_labels(run, jobs, args.enable)
        if args.command == "set-nicknames":
            return await nicknames.apply(run, jobs, account)
        if args.command == "audit-nicknames":
            return await nicknames.audit(run, jobs)
        if args.command == "audit":
            return await labels.audit(run, jobs)
        if args.command == "archive":
            from canvas_mcp.course_history.cartridge import archive

            return await archive(run, jobs, account, token, start=args.enable_export)
        if args.command == "survey":
            from canvas_mcp.course_history.exports import survey

            return await survey(run, jobs, account)
        if args.command == "request":
            from canvas_mcp.course_history.exports import request_pair

            return await request_pair(run, jobs, account)
        raise Hold("COMMAND_UNSUPPORTED")
    finally:
        clear_request_credentials()


def main() -> int:
    from canvas_mcp.course_history.journal import Hold, Run
    from canvas_mcp.private_http import quiet_http_logs

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inventory")
    sub.add_parser("inspect").add_argument("ids", nargs="+")
    sub.add_parser("sections").add_argument("ids", nargs="+")
    sub.add_parser("preview").add_argument("selection", type=Path)
    sub.add_parser("list-nicknames")
    sub.add_parser("preview-nicknames").add_argument("selection", type=Path)
    personal = sub.add_parser("set-nicknames")
    personal.add_argument("--enable-personal", action="store_true", required=True)
    personal.add_argument("--plan-sha256", required=True)
    personal.add_argument("--ids", nargs="+")
    for name in ("build", "verify"):
        sub.add_parser(name).add_argument("--plan-sha256", required=True)
    archive = sub.add_parser("archive")
    archive.add_argument("--enable-export", action="store_true")
    archive.add_argument("--plan-sha256", required=True)
    archive.add_argument("--ids", nargs="+")
    apply = sub.add_parser("apply")
    apply.add_argument("--enable", choices=["course"], required=True)
    apply.add_argument("--plan-sha256", required=True)
    apply.add_argument("--ids", nargs="+")
    for name in ("survey", "audit", "audit-nicknames"):
        survey = sub.add_parser(name)
        survey.add_argument("--plan-sha256", required=True)
        survey.add_argument("--ids", nargs="+")
    request = sub.add_parser("request")
    request.add_argument("--plan-sha256", required=True)
    request.add_argument("--enable-export", action="store_true", required=True)
    request.add_argument("--ids", nargs="+", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with Run(args.root) as run, quiet_http_logs():
            result = asyncio.run(execute(args, run))
            print(json.dumps(result, sort_keys=True))
            return 2 if result.get("held") else 0
    except Hold as exc:
        print(json.dumps({"status": "HELD", "reason": exc.code}))
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "HELD",
                    "reason": "LOCAL_OR_CONNECTION_FAILURE",
                    "type": type(exc).__name__,
                }
            )
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
