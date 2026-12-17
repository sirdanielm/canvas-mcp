"""Launch the gradebook service; grade and comment writes have separate opt-ins."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
# Isolated Python (-I) omits the script directory; use only these pinned siblings.
sys.path[:0] = [str(ROOT / "src"), str(SCRIPT_DIR)]
COURSES = {"core": "363308", "advanced": "374070"}
READ_ONLY_TOOLS = frozenset(
    {
        "get_canvas_gradebook",
        "preview_gradebook_changes",
        "get_gradebook_push_status",
    }
)

DOTTIE_SCORE_READ_TOOLS = frozenset(
    {
        "get_canvas_gradebook",
        "preview_gradebook_changes",
        "prepare_gradebook_score_batch",
        "get_gradebook_batch_status",
        "reconcile_gradebook_push",
    }
)
DOTTIE_SCORE_WRITE_TOOLS = frozenset(
    {"authorize_gradebook_batch", "execute_gradebook_batch_chunk", "revoke_gradebook_batch"}
)


async def apply_dottie_score_profile(server: FastMCP, *, enable_push: bool) -> None:
    """Expose only the reviewed JSON-score control path, never spreadsheet imports."""
    allowed = DOTTIE_SCORE_READ_TOOLS | (DOTTIE_SCORE_WRITE_TOOLS if enable_push else set())
    for tool in await server.list_tools(run_middleware=False):
        if tool.name not in allowed:
            server.local_provider.remove_tool(tool.name)
    if {tool.name for tool in await server.list_tools(run_middleware=False)} != allowed:
        raise RuntimeError("The exact score profile could not isolate its reviewed tools.")


async def apply_read_only_profile(server: FastMCP) -> None:
    """Retain exactly the reviewed snapshot, comparison and local-status tools."""
    for tool in await server.list_tools(run_middleware=False):
        if tool.name not in READ_ONLY_TOOLS:
            server.local_provider.remove_tool(tool.name)
    surviving = {tool.name for tool in await server.list_tools(run_middleware=False)}
    if surviving != READ_ONLY_TOOLS:
        raise RuntimeError("The explicit read-only gradebook profile is unavailable")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", choices=list(COURSES))
    parser.add_argument(
        "--call",
        choices=[
            "get_canvas_gradebook",
            "preview_gradebook_changes",
            "prepare_gradebook_refresh",
            "verify_gradebook_refresh",
            "prepare_gradebook_push",
            "get_gradebook_push_status",
            "reconcile_gradebook_push",
            "confirm_gradebook_push",
            "prepare_gradebook_comment_push",
            "reconcile_gradebook_comment_push",
            "confirm_gradebook_comment_push",
            "request_gradebook_get_refresh",
            "get_gradebook_get_refresh_status",
            "review_gradebook_edits",
            "select_gradebook_review_batch",
            "prepare_gradebook_score_batch",
            "prepare_gradebook_comment_batch",
            "get_gradebook_batch_status",
            "revoke_gradebook_batch",
            "authorize_gradebook_batch",
            "execute_gradebook_batch_chunk",
        ],
    )
    parser.add_argument(
        "--arguments", default="{}", help="JSON tool arguments; no student rows"
    )
    parser.add_argument("--state-dir", type=Path, default=ROOT / "local_gradebooks")
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Expose only snapshot, EDIT comparison and push status; exclude worker coordination",
    )
    parser.add_argument(
        "--dottie-exact-scores",
        action="store_true",
        help="Restrict MCP to the private JSON-only approve, dispatch and verify score lane",
    )
    parser.add_argument(
        "--enable-push",
        action="store_true",
        help="Register the separately confirmed Canvas write tool",
    )
    parser.add_argument(
        "--enable-comments",
        action="store_true",
        help="Register the separately confirmed comment-only tool; does not enable grades",
    )
    parser.add_argument(
        "--comment-approval-seconds",
        type=int,
        default=600,
        help="Future comment preview approval window (600–1800 seconds); score windows stay 600.",
    )
    parser.add_argument(
        "--owner-adapter", type=Path,
        help="Explicit private owner-policy Python file; never a tool argument",
    )
    parser.add_argument(
        "--owner-adapter-sha256",
        help="Reviewed SHA-256 pin of the exact private owner-policy source",
    )
    args = parser.parse_args()
    if (args.owner_adapter is None) != (args.owner_adapter_sha256 is None):
        parser.error("--owner-adapter and --owner-adapter-sha256 are required together")
    if args.read_only and (args.enable_push or args.enable_comments):
        parser.error("--read-only cannot be combined with writer enablement")
    if args.read_only and args.call is not None and args.call not in READ_ONLY_TOOLS:
        parser.error("--read-only excludes this tool")
    if args.dottie_exact_scores:
        if args.read_only or args.enable_comments:
            parser.error("Exact scores cannot be combined with another profile or comment writes")
        if args.enable_push and args.owner_adapter is None:
            parser.error("Exact score writes require a pinned private owner policy")
        allowed = DOTTIE_SCORE_READ_TOOLS | (DOTTIE_SCORE_WRITE_TOOLS if args.enable_push else set())
        if args.call is not None and args.call not in allowed:
            parser.error("Exact score profile excludes this tool")
    if not 600 <= args.comment_approval_seconds <= 1800:
        parser.error("--comment-approval-seconds must be between 600 and 1800")
    # Prevent unrelated .env files from enabling features or logging identities.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    from sdm_canvas_launcher import SERVICE, keychain, read_connection

    from canvas_mcp.gradebook.client import GradebookClient, GradebookError
    from canvas_mcp.gradebook.model import summary
    from canvas_mcp.gradebook.server import create_server
    from canvas_mcp.gradebook.store import Store

    try:
        origin = read_connection()
        if origin != "https://fcps.instructure.com":
            raise GradebookError(
                "Configured class IDs belong to fcps.instructure.com; Canvas origin differs."
            )
        token = keychain().get_password(SERVICE, origin)
        if not token:
            raise GradebookError("Canvas Keychain credential is unavailable.")
        client = GradebookClient(origin, token)
        store = Store(args.state_dir)
        if args.snapshot:

            async def fetch() -> None:
                try:
                    snapshot = await client.snapshot(COURSES[args.snapshot])
                    artifact_id, path = store.save("snapshot", snapshot)
                    print(
                        json.dumps(
                            {
                                **summary(snapshot),
                                "snapshot_id": artifact_id,
                                "local_file": str(path),
                                "canvas_writes": 0,
                            }
                        )
                    )
                finally:
                    await client.close()

            asyncio.run(fetch())
        else:
            bindings = (
                {}
                if (args.read_only or args.dottie_exact_scores)
                else json.loads(
                    (ROOT / "config/sdm-gradebook-workbooks.json").read_text(
                        encoding="utf-8"
                    )
                )
            )
            # Optional local controller; a missing worker configuration does not
            # disable the existing standalone Canvas snapshot/review tools.
            get_control = None
            if not args.read_only and not args.dottie_exact_scores:
                from sdm_gradebook_worker import (
                    DEFAULT_CONFIG,
                    google_client,
                    load_config,
                )

                if DEFAULT_CONFIG.exists():
                    config = load_config(DEFAULT_CONFIG)
                    if Path(config["state_dir"]).resolve() != store.root.resolve():
                        raise GradebookError("Worker and MCP gradebook stores differ.")
                    from canvas_mcp.gradebook.get_refresh_control import (
                        GetRefreshControl,
                    )

                    get_control = GetRefreshControl(
                        lambda: google_client(config, bindings),
                        store,
                        bindings,
                        config["instance_id"],
                    )
            # Source publication does not adopt an operator's private policy.
            # Missing configuration retains a source-owner hold on score sends.
            owner_options = {}
            if not args.read_only:
                from canvas_mcp.gradebook.owner_config import load_owner_policy

                owner_options = load_owner_policy(
                    args.owner_adapter, args.owner_adapter_sha256
                ).server_options(enable_qualified_comments=args.enable_comments)
            server = create_server(
                client,
                store,
                COURSES,
                bindings,
                enable_push=args.enable_push,
                enable_comments=args.enable_comments,
                **owner_options,
                get_refresh_control=get_control,
                comment_approval_seconds=args.comment_approval_seconds,
                exact_score_profile=args.dottie_exact_scores,
            )
            if args.read_only:
                asyncio.run(apply_read_only_profile(server))
            if args.dottie_exact_scores:
                asyncio.run(apply_dottie_score_profile(server, enable_push=args.enable_push))
            if args.call:
                from fastmcp import Client

                async def call() -> None:
                    try:
                        async with Client(server) as mcp:
                            result = await mcp.call_tool(
                                args.call, json.loads(args.arguments)
                            )
                            print(json.dumps(result.data))
                    finally:
                        await client.close()

                asyncio.run(call())
            else:
                server.run()
        return 0
    except GradebookError as exc:
        print(str(exc), file=sys.stderr)
    except Exception:
        print(
            "Gradebook startup failed. Check saved Canvas connection and Keychain access.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
