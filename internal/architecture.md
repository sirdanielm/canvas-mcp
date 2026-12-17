# Architecture & Key Components

> Design reference extracted from CLAUDE.md.

## Architecture Overview

### Core Design Patterns
- **FastMCP framework**: Built on FastMCP for robust MCP server implementation with proper tool registration
- **Type-driven validation**: All MCP tools use `@validate_params` decorator with sophisticated Union/Optional type handling
- **Dual-layer caching**: Bidirectional course code ↔ ID mapping via `course_code_to_id_cache` and `id_to_course_code_cache`
- **Flexible identifiers**: Support for Canvas IDs, course codes, and SIS IDs through `get_course_id()` abstraction
- **ISO 8601 standardization**: All dates converted via `format_date()` and `parse_date()` functions

### MCP Tool Organization
- **Progressive disclosure**: List → Details → Content → Analytics pattern
- **Functional grouping**: Tools organized by Canvas entity (courses, assignments, discussions, messaging, etc.)
- **Consistent naming**: `{action}_{entity}[_{specifier}]` pattern
- **Educational analytics focus**: Student performance, completion rates, missing work identification
- **Discussion workflow**: Browse → View → Read → Reply pattern for student interaction
- **Messaging workflow**: Analytics → Target → Template → Send pattern for automated communications

### API Layer Architecture
- **General MCP requests**: General Python tools use `make_canvas_request()`; gradebook, course mirror and optional TypeScript paths have separate transports/contracts
- **Form data support**: Messaging endpoints use `use_form_data=True` for Canvas compatibility
- **Automatic pagination**: `fetch_all_paginated_results()` handles Canvas pagination transparently
- **Async throughout**: All I/O operations use async/await
- **Graceful error handling**: Returns JSON error responses rather than raising exceptions
- **Privacy protection**: Student data anonymization via configurable `anonymize_response_data()`

## Key Components

### Tool Annotations (MCP hints)

Every `@mcp.tool()` must declare what it does to the world. `tests/test_tool_metadata.py`
enforces this: a tool is read-only, or it answers **both** write questions. A bare
`@mcp.tool()` fails CI — which is how [#200](https://github.com/vishalsachdev/canvas-mcp/issues/200)
reached a user in the first place.

The gate enumerates the **live registry with every feature gate switched on**
(`EXECUTE_TYPESCRIPT_ENABLED`, `STUDENT_WRITE_TOOLS`), because coverage has to follow
capability rather than default configuration. Checking only the default set would
have passed while `execute_typescript` — arbitrary TypeScript against the caller's
Canvas token — shipped with no annotations at all. A separate test asserts those
tools really are present, so the fixture cannot silently stop working and shrink
what the gate covers.

| Hint | Set when |
|------|----------|
| `readOnlyHint=True` | The tool performs no writes. Nothing else needs setting. |
| `destructiveHint` | **`False` means "performs only additive updates"** — the MCP spec's wording, not "doesn't delete". |
| `idempotentHint` | `True` when repeating the call with the same arguments has no additional effect. |

**`destructiveHint` follows the spec, not a local convention** ([#204](https://github.com/vishalsachdev/canvas-mcp/issues/204)).
The convention had been "destructive == deletes", which left `bulk_grade_submissions`
and `edit_page_content` claiming to be additive-only while they overwrite grades and
page bodies. A client has no way to know the server meant something narrower, so the
tools that *replace* data are marked destructive even though they delete nothing:

- **Destructive**: `bulk_grade_submissions`, `grade_with_rubric`, `edit_page_content`,
  `bulk_update_pages`, `fix_accessibility_issues`, all `update_*`, `upload_course_file`
  (`on_duplicate="overwrite"`), `create_student_anonymization_map` (rewrites its local
  CSV), `execute_typescript`, and every `delete_*`.
- **Additive**: `create_announcement`, `create_assignment`, `create_discussion_topic`,
  `create_module`, `create_rubric_from_csv`, `post_*`/`reply_*`, `send_*`,
  `add_module_item`, `assign_peer_review`, `mark_conversations_read`.

**Check the effect and the preconditions.** `create_page` with
`front_page=True` displaces the current front page. `create_rubric` carries a
destructive hint, but its assignment preflight refuses creation before any
write if it finds `rubric`, `rubric_settings` or `use_rubric_for_grading`.
Use `update_rubric` with preview and confirmation to edit a rubric.
`associate_rubric` explicitly replaces an association and can overwrite
`use_for_grading` and `purpose` even for the same rubric. Never substitute
creation or reassociation for an edit.

`mark_conversations_read` is a deliberate, documented exception. It replaces a read
flag, so a strict reading would call it destructive — but nothing user-authored is
lost, the prior state is restorable through the same API, and marking an inbox read
is the archetypal benign toggle. Over-flagging costs real signal: a client that
prompts for everything trains users to click through the prompts that matter. Revisit
if a client ever surfaces these hints differently.

`mark_planner_item_complete` looks like the same toggle but is **not** covered by
that exception, and is marked destructive. Canvas's planner-override create and
update both call `sync_module_requirement_done`, so ticking course content also
completes its "Mark as done" module requirement, and `complete=False` un-completes
it and re-evaluates progression, which can re-lock later modules. That is course
progress, not personal display state. For the same reason the tool requires
`mark_module_item_done` to be permitted (operator ceiling and course policy) for
course content, so a course that excludes that tool cannot have it bypassed.

Idempotency is a separate axis, and it is judged on the tool's **whole effect, not
just its primary resource**. A tool is non-idempotent if *any* supported input makes
a repeat produce an additional external effect — the hint is per-tool, and a host
retrying a timed-out call cannot know which arguments were used. Concretely:

- `update_*`, most `delete_*` and `edit_page_content` converge on the same end state → idempotent.
- Every `delete_*` tool is two-step since #318 (preview without a token → single-use
  token bound to the exact target set and titles → confirm). That also made
  `delete_announcements_by_criteria` idempotent: it used to re-query by criteria and
  slice `matched[:limit]`, so an identical retry deleted the **next** batch. Now a retry
  either previews (no token) or is refused (spent token). The general lesson stands: a
  tool that **re-derives its target set at call time** is rarely idempotent unless the
  confirmation binds that set.
- Anything that creates a record does not — including `upload_course_file`, whose
  default `on_duplicate="rename"` writes a new file every call.
- `bulk_grade_submissions` and `grade_with_rubric` settle on the same *score*, but
  append a **new submission comment** whenever `comment` is supplied → **not** idempotent.
- `update_page_settings` and `bulk_update_pages` settle on the same *body*, but
  re-notify the whole course whenever `notify_of_update=True` → **not** idempotent.
  (`edit_page_content` does not expose that option, which is why it differs from its
  two siblings.)

A retry that silently duplicates feedback to every student in a course, or notifies
a class twice, is exactly the harm this hint exists to prevent.

### Write policy: which side-effect tools exist (GHSA-hmr8)

`core/tool_policy.py` classifies every registered tool as `read`, `canvas_write`,
`local_write` or `code_exec`, and `server.main()` removes every side-effect tool the
operator has not allowed through `ALLOWED_WRITE_TOOLS` before the server starts
serving. A removed tool is gone from the registry, so it is neither listed nor
callable by name. Unset means read-only on both transports; `all`
excludes code execution; unknown names stop startup. The policy runs after the
registration gates (`CANVAS_ROLE`, `STUDENT_WRITE_TOOLS`,
`EXECUTE_TYPESCRIPT_ENABLED`), so it can only narrow them.

This is the boundary for prompt injection, not the confirmation tokens. A token
binds a write to the exact request that was previewed; it does not prove a person
saw the preview, because the model receives the token and can redeem it itself.
Human authorization comes from the client's tool-approval step. The classification
is explicit rather than read from `read_only_hint` (`download_course_file` was
annotated read-only while writing files), and
`tests/security/test_tool_policy.py` requires it to cover every tool, agree with
the annotations, and fail closed for a tool it does not know.

### Parameter Validation System
- `validate_parameter()`: Runtime type coercion supporting complex types
- `@validate_params`: Automatic validation decorator for all MCP tools
- Handles Union types, Optional types, string→JSON conversion, comma-separated lists

### Course Identifier Handling
- `get_course_id()` resolves course aliases, rejects unknown or ambiguous
  matches and preserves validated explicit `sis_course_id:` identifiers.
- Use `resolve_numeric_course_id()` when a caller requires a numeric Canvas ID.
- `get_course_code()`: Reverse lookup from ID to human-readable code
- `refresh_course_cache()`: Rebuilds identifier mapping from Canvas API

### Analytics Engine
- `get_student_analytics()`: Multi-dimensional educational data analysis
- `get_assignment_analytics()`: Statistical performance analysis with grade distribution
- `get_peer_review_completion_analytics()`: Peer review tracking and completion analysis
- `get_peer_review_comments()`: Extract actual peer review comment text and analysis
- `analyze_peer_review_quality()`: Comprehensive comment quality analysis with metrics
- `identify_problematic_peer_reviews()`: Automated flagging of low-quality reviews
- Temporal filtering (current vs. all assignments)
- Risk identification and performance categorization

### Messaging System
- `send_conversation()`: Core Canvas messaging with form data support
- `send_peer_review_inbox_messages()`: Direct Canvas Inbox messages about incomplete peer reviews
- `send_peer_review_followup_campaign()`: Complete analytics → messaging pipeline
- Privacy-aware: Works with anonymization while preserving functional user IDs

## SDM authoring, gradebook and GrAss boundaries

The SDM launchers are separate local installations: curriculum authoring uses
macOS Keychain credentials and a narrow client/server tool allowlist; gradebook
operations use exact workbook bindings, immutable Canvas observations, preserved
Edit baselines and a durable refresh/publish journal. The read-only refresh
worker does not import the Canvas publisher. A successful mirror refresh can
write the bound Google workbook while making only GET requests to Canvas.

The publisher has separately enabled score/excusal and comment lanes. Comment
delivery requires `--enable-comments` and its own exact private preview approval;
score enablement does not register comment confirmation. Both lanes retain durable
uncertainty and independent GET readback. These controls do not authenticate an
academic acceptance or connect the proposed accepted-pair RELEASE bridge. Keep
uncertain operations held for reconciliation; the refresh worker cannot publish.

Shared GrAss result/registry/review development belongs to LocalGrAss. Its
original-byte source verifier and quarantined recovery prototype are implemented
foundations. The Canvas receipt/PIN capture port, authenticated DECIDE-only review
and fake-only decision-to-release bridge have controlled integration evidence.
Real source/policy admission, scoped academic RELEASE and accepted-pair delivery
remain separate owner connections. Quinn/local AI is optional. See the
[canonical contract pointer](../docs/GRASS_GREENFIELD_ARCHITECTURE_CONTRACT.md)
and [production connection plan](https://github.com/sirdanielm/LocalGrAss/blob/main/docs/PRODUCTION_CONNECTION_PLAN.md).

The intended grading path admits Canvas submissions and teacher-folder/paper
evidence with their source provenance intact, then carries score and feedback
from one saved result through local inspection/QC and the protected proposal
inbox. GrAss's importer preserves GET/EDIT and teacher fields. The authenticated
Unit 1 teacher-decision-to-native-EDIT route is maintained source with a retained
bounded case qualification. The ordinary participation receiver is also maintained
source; its selected private reader/owner dependencies retain explicit pins and
separate installed qualification. The older accepted-pair RELEASE
prototype remains separate. A past qualification does not establish installed
parity or authority for a new case.
Reuse the central identity and publisher boundaries. A successful proposal
import does not prove teacher acceptance, downstream application or either
delivery channel. See the [current grading flow](../docs/goals-and-status.md#grading-flow)
and [integration contract](../docs/grass-workflow-integration.md).
