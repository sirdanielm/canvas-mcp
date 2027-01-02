"""Opt-in stdio profile for unpublished quiz drafts."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastmcp import FastMCP
from mcp.types import ToolAnnotations

from ..core.tool_policy import apply_tool_policy, resolve_tool_policy
from ..core.validation import validate_params

if TYPE_CHECKING:
    from .service import QuizService

WRITER = "create_unpublished_quiz_set"
EXPORTER = "create_quiz_verification_export"


def register_quiz_tools(mcp: FastMCP, service: QuizService) -> None:
    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    @validate_params
    async def inspect_quiz_drafts(
        course_id: str, unit: int, part: str = "review"
    ) -> dict[str, Any]:
        """Read and verify a course's draft banks and random draws or preview the next phase. Part is common or review."""
        return await service.execute(course_id, unit, part)

    @mcp.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    @validate_params
    async def create_unpublished_quiz_set(
        course_id: str, unit: int, part: str, preview_sha256: str
    ) -> dict[str, Any]:
        """Stage or selectively import only the operator-bound draft. First inspect the exact unit and part. The digest binds one phase, never approval. Never publish. Reinspect pending or uncertain outcomes."""
        return await service.execute(course_id, unit, part, preview_sha256)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    @validate_params
    async def inspect_quiz_export(course_id: str) -> dict[str, Any]:
        """Check all profile quizzes against their live receipts. Preview a selective export or retrieve its accepted private archive. Does not create an export or update Canvas."""
        return await service.export(course_id)

    @mcp.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    @validate_params
    async def create_quiz_verification_export(
        course_id: str, preview_sha256: str
    ) -> dict[str, Any]:
        """Request one private export containing only the verified quiz assignments in this operator profile. Requires an exact export preview and separate allowlist. Never publish or notify."""
        return await service.export(course_id, preview_sha256)


async def build(service: QuizService, raw: str | None) -> FastMCP:
    selected = raw.strip() if raw and raw.strip() in {WRITER, EXPORTER} else "none"
    service.write_enabled = selected == WRITER
    service.export_enabled = selected == EXPORTER
    mcp = FastMCP(name="Canvas draft quiz authoring")
    register_quiz_tools(mcp, service)
    await apply_tool_policy(mcp, resolve_tool_policy(selected, "stdio"))
    names = {tool.name for tool in await mcp.list_tools(run_middleware=False)}
    if names != {"inspect_quiz_drafts", "inspect_quiz_export"} | (
        {selected} if selected != "none" else set()
    ):
        raise RuntimeError("Unexpected quiz tool registry")
    return mcp
