"""Start the dedicated teacher quiz MCP on local stdio."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path


def main() -> None:
    os.umask(0o077)
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root / "scripts")]
    from sdm_canvas_launcher import (
        SERVICE,
        keychain,
        launch_environment,
        read_connection,
    )

    from canvas_mcp.quiz_authoring.profile import ORIGIN, Profile
    from canvas_mcp.quiz_authoring.server import build
    from canvas_mcp.quiz_authoring.service import QuizService

    p = Profile.read(args.profile)
    if read_connection() != ORIGIN:
        raise ValueError("Connection mismatch")
    token = keychain().get_password(SERVICE, ORIGIN)
    if not token or any(ch.isspace() for ch in token):
        raise ValueError("Connection required")
    os.environ.update(launch_environment(ORIGIN, token))
    os.environ["LOG_API_REQUESTS"] = "false"
    mcp = asyncio.run(build(QuizService(p), os.environ.get("ALLOWED_WRITE_TOOLS")))
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
