# Portable source and private runtime composition

Repository promotion preserves reusable transport, comparison and proposal code.
An installed process, private owner policy, teacher decision and delivery receipt
retain their own bindings. Publishing this source neither reloads a service nor
changes an existing operation's expiry, ownership or reconciliation state.

## Owner policy

The gradebook launcher accepts `--owner-adapter` and
`--owner-adapter-sha256` together. The adapter is an explicitly selected absolute
Python file, owned by the current operator, mode `0600`, with no symlink or hard
link and an exact SHA-256 pin. It exports `create_owner_policy()` returning
`canvas_mcp.gradebook.owner_config.OwnerPolicy`.

Keep actual targets, owner imports and private source references in that adapter.
The policy supplies synchronous source-scope and protected-target classifiers,
plus the applicable score-owner, paired-score-owner and comment-release
factories. A source pin verifies bytes; the configured owner must independently
check current source, teacher authority and durable operation history. Adapter
initialization errors are translated to fixed messages without private payloads.
Providing a release factory declares a capability; the launcher also requires
`--enable-comments` before enabling its qualified comment tools.

Without an adapter, launcher score sends stay held while reads remain available.
The explicit read-only profile does not load the adapter. Library callers may
supply trusted callbacks directly to `create_server`; MCP arguments cannot select
an adapter, private path, owner callback or raw release body. Batch execution must
apply the same source-owner boundary as individual score operations.

## Privacy review checkpoint (2026-12-13)

Use the [existing student PIN policy](STUDENT-PIN-POLICY.md) only for authorized
private derived copies. Keep Canvas/Google originals, exact turn-ins, roster
crosswalks, and native comments unchanged and in their approved private scope.
A name-based match, copied template, missing provider placement, or mismatched
version/attempt is not proof that work was submitted. Hold unknown templates and
unverified copies or edits rather than reusing a stale review or downgrading to
raw forwarding.

An approved connector read is not permission to export or send a document.
Verify the acting course role, explicit scope and allowlisted destination, and
enforce that operation's own permission. For any separately authorized remote
inference handoff, require an independently reviewed minimum derivative bound
to exact bytes. Check visible and embedded identity, including handwriting,
filename/title, metadata, selectable text, OCR, annotations, links, comments,
hidden/revision content and media. Unknown or residual identity holds locally;
never pass the original as fallback. PINs and linkable pseudonyms stay private.

Verify private destination access and reopen exact content before reporting
staged, sent or read back. Preserve existing retention/access policy. For
shared dashboards, Sites/Atlas, MWO, Budget and aggregate logs emit only
non-identifying counts and status; no student rows, target IDs, private links,
raw responses or feedback. The presence of local source and fictional tests
does not establish guard behavior in every installed caller, or change hosted
role defaults, publication policy or provider access.

## Checklist score profile

A private checklist launcher can supply `checklist_score_owner_factory` through
the pinned `OwnerPolicy`. It calls `create_server` with `enable_push=True`,
`enable_exact_checklist_profile=True`, the two configured course bindings,
the source and protected-target classifiers, and a synchronous
`checklist_activation_check`. The check returns `None` for an active scope
and raises otherwise. The server runs it before opening the ledger and on
every tool call. The ordinary launcher's `--enable-push` flag serves the
ordinary gradebook profile.

Initialization rejects a combined checklist and refresh, comment, or other
score-owner configuration. The exclusive profile exposes four
[checklist commands](sdm-gradebook-workflow.md#manual-paper-credit-reconciliation).
The owner uses the canonical ledger, checks the exact stored review and target
at dispatch, enforces teacher approval and prior-send history, and retains the
independent protected readback. Keep scope, student records and approval
material in the operator's private store.

## Other private references

- `TextCommentDelivery` and its fresh-completion subclass require an explicit
  `canonical_root`. Store and ledger identities must match it exactly.
- Manual native readers require an owner-supplied `native_source_ref`; manifests
  cannot choose their own judge. Exact source bytes are rechecked on replay.
- Unit 2 typed capture uses registered bounded read-only ranges and a separately
  pinned sink. The CLI and public capture receipt carry metadata only; native
  cell values belong in the private sink.
- Optional whole-number GET display belongs in the existing private workbook
  binding's `get_whole_number_display` object. Its exact fields are `origin`,
  `spreadsheet_id`, `course_id` and `assignment_ids`. Only explicitly selected
  100-point points assignments receive `NUMBER` pattern `0`. Missing policy
  retains the canonical renderer; malformed policy holds before a Canvas read.
  This changes display only, preserving the numeric value, EDIT fields and B2.

## Reproducible integration checks

The default suite runs fictional transports and portable contracts. Native
integrations remain available with explicitly selected local source and pins;
no implementation is discovered from an operator home directory or copied into
public fixtures. Selecting a native source requires its listed pins; missing pins
or changed bytes fail the test. Unselected optional integrations report explicit
skips. Unit 2 integrations also reject a pin supplied without its source path;
LocalGrAss integrations select on the source path.

| Integration | Required environment variables |
| --- | --- |
| LocalGrAss participation planner and bounded file helper | `LOCALGRASS_PARTICIPATION_STAGE_SOURCE`, `LOCALGRASS_PARTICIPATION_STAGE_SHA256`, `LOCALGRASS_PARTICIPATION_FILES_SHA256` |
| LocalGrAss reader stage | `LOCALGRASS_READER_STAGE_SOURCE`, `LOCALGRASS_READER_STAGE_SHA256` |
| Unit 2 native reader | `CANVAS_UNIT2_NATIVE_READER_SOURCE`, `CANVAS_UNIT2_NATIVE_READER_SHA256` |
| Unit 2 native capture sink | `CANVAS_UNIT2_CAPTURE_SINK_SOURCE`, `CANVAS_UNIT2_CAPTURE_SINK_SHA256` |

For the fictional Unit 2 cached review check, set `UNIT2_CANONICAL_SOURCE_DIR`
to the reviewed GrAss `tools/unit2` directory and use Node.js 22.18 or later
through `UNIT2_NODE_PATH` or `PATH`. Run `pytest tests/test_unit2_cached_review.py`.
For replay, supply independent `FilePin` values for `key_cue_catalog.mjs` and
`catalog_compact_feedback.mjs` when the pinned preparer imports them. The loader
links only the supplied module bytes in memory. A successful replay still holds
the preview for assignment review and authorizes no delivery.

Record exact source pins, passed cases and optional skips privately. Keep native
integration evidence separate from portable CI and installed adoption. A source
repair does not turn an uncertain write into a retryable one.
