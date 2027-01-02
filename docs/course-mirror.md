# Local course mirror

For native Canvas packages, private semester labels and official name or code
previews, use the separate [course history operator](course-history.md).
Its explicit action flags have no effect on this read-only mirror.

The local mirror supports content GETs, deterministic offline QC/comparisons, link
inventory, and local description proposals. It has no apply, push, publish, delete,
grading, or messaging command. The existing authoring and gradebook services are
separate capabilities; using this CLI does not enable or call their writers.

## Scope and authority

The active capture allowlist contains current Chemistry and Advanced Chemistry,
plus the specifically authorized Chemistry FALL24 and Chemistry SPR25 source
courses, at the configured FCPS Canvas origin. Current courses must return
`workflow_state=available`; only the two exact historical IDs may also be
unpublished or completed. Advisory is excluded from fresh captures; its old
snapshots remain verifiable for historical evidence. Unpublished assignments inside those published
courses are retained as context and labeled by their actual publication state.
The unrelated public-webpage course is outside scope.

Canvas remains the source of truth. Captures are observations over a time interval,
not server-side atomic backups. Keep the archive under Git-ignored
`local_gradebooks/`. Student rosters, grades, submissions, replies, and paid/model
calls are outside this content collector. Existing gradebook tooling remains the
separate path for authorized private grade/status snapshots. Permanent PINs come
from its registry-bound `Student Info` source, described in the
[PIN policy](STUDENT-PIN-POLICY.md); this content mirror is not an identity registry.
A content snapshot or description proposal also does not admit evidence into the
[new grading workflow](grass-workflow-integration.md).

For retained electronic submissions, use the separately installed
[private Canvas library and LocalGrAss lookup](grass-workflow-integration.md#retained-canvas-submission-library).
That accepted-capture workflow has its own submission manifests, retained bytes
and intake receipts. This content collector's exclusions describe this CLI;
they do not describe the full private library. Keep course-content QC,
submission-capture coverage and downstream grading admission separate.

## Daily commands

The control interface is `scripts/course_mirror.py`; there is currently no control
spreadsheet, dashboard, background refresh, or automatic baseline selection. `status`
lists local snapshots with their capture times, course scope, and `qc_ok` result.
Use a snapshot with `qc_ok: true` for comparisons or drafting.

Run from the repository root using its existing Python environment:

For a fresh macOS checkout, install with
`uv sync --frozen --group dev --extra local-keychain`, then follow the
[Keychain setup and connection checks](sdm-canvas-authoring-workflow.md#local-setup-and-connection-checks).
`get` requires that saved connection and its fixed FCPS origin; the offline commands
do not require a Canvas credential.

```bash
.venv/bin/python scripts/course_mirror.py get
.venv/bin/python scripts/course_mirror.py status
.venv/bin/python scripts/course_mirror.py verify PATH_TO_SNAPSHOT
.venv/bin/python scripts/course_mirror.py audit PATH_TO_SNAPSHOT
.venv/bin/python scripts/course_mirror.py diff OLD_SNAPSHOT NEW_SNAPSHOT --output local_gradebooks/course_mirror/reports/unique-delta.json
.venv/bin/python scripts/course_mirror.py links PATH_TO_SNAPSHOT --output local_gradebooks/course_mirror/reports/unique-links.json
.venv/bin/python scripts/course_mirror.py resources-check PATH_TO_EXISTING_ARCHIVE
```

For a refresh and delta check, run `status` and record the intended baseline path,
then run `get`. Its JSON output gives the new `snapshot_path`, request count, QC,
course counts, and audit findings. Run `diff BASELINE_PATH NEW_SNAPSHOT_PATH`
separately to calculate the delta; `get` does not calculate or save a delta report.
Use `--output` with `diff`, `audit`, or `verify` to retain a report, and choose a new
filename each time. `links` requires `--output`; it saves the full private link map
there and prints only summary counts.

`get` defaults to `core advanced`. Historical captures require explicit
`--courses historical_311463 historical_311462`; Advisory is not a capture choice.
`get` and `status` accept `--root` to select a different local snapshot directory;
their default is `local_gradebooks/course_mirror/` under the repository root.
The Keychain connection is the same one used by the installed Canvas launcher;
the Canvas API token never enters command arguments, snapshot JSON, or reports.
Raw Canvas responses can contain signed resource URLs, so keep snapshots and link
maps private. Only `get` and `files-get` read the existing Keychain credential or reach Canvas.
All other commands work offline.

Every GET run creates a new timestamped directory. It saves each completed endpoint
and updates a durable manifest; a failed or interrupted run remains `INCOMPLETE`.
Run `get` again to create a fresh capture. This first version does not combine a
partial capture with later data or silently select an older baseline. `status`
shows incomplete and valid captures; choose an explicit baseline. No capture is
deleted or rewritten by refresh.

Only full paginated lists can establish absence. A refresh fetches complete content
lists for a later local comparison; it does not claim a universal Canvas delta API
or download only changed objects. Runtime depends on endpoint count, pagination,
latency, and rate limiting. Traffic is sequential, with
100-page limits per endpoint, a 30-second request timeout, and up to three attempts
for 429/502/503/504. A `Retry-After` above 15 seconds or a nonnumeric value stops for
a later fresh run. Network exceptions also stop the capture. No auth retries,
redirect following, or cross-origin/cross-endpoint pagination is allowed.

## Captured and excluded surfaces

Captured: course/syllabus, settings, navigation, sections without roster lists,
assignment descriptions and section-date summaries, assignment groups, modules and
all their items, pages and page bodies, rubrics and details, file metadata, Classic
Quizzes/questions, and announcements. Exact scope and exclusions are in each manifest.

The base content snapshot does not refresh Google exports, file bytes, New Quizzes/item banks,
submission/grade data, exact override endpoint records, or histories. Existing Google
exports stay in the earlier private archive. `resources-check` verifies their hashes
and sizes; it is not a Google freshness or permission check. Use the Drive connector
for a deliberate linked-resource refresh and retain its revision time and capture
time separately. `links` inventories absolute HTTP(S) HTML hyperlinks/image references,
module URLs, and opaque LTI launch URLs. Relative URLs and other schemes are excluded;
it does not fetch the targets or check for broken links. A resolvable Google ID is not
proof of student visibility.

### Materializing an admitted native export

`scripts/materialize_course_export.py --output NEW_PRIVATE_RUN_DIR` accepts one
connector export reference through noninteractive standard input. The callable
`canvas_mcp.mirror.export_materializer.materialize_export` accepts the same object
in process: exactly `download_url`, `mime_type`, and `expected_bytes`. Only use the
connector's returned top-level download reference after a separate metadata and
teaching-content admission check. This helper does not obtain credentials, invoke
Drive exports, or decide whether a resource contains student information.

Never interpolate a download reference into shell commands, arguments, environment
variables, logs, or a durable request file, including reversibly encoded forms.
Use a non-echoing stdin pipe or the direct callable API. The CLI refuses a terminal
input stream and prints only aggregate status; invalid arguments are never echoed.
It has no `--url` option. `--help` is safe without a reference.

The helper admits only HTTPS subdomains of the connector's file-delivery origin,
with no user information, explicit port, fragment, redirects, ambient proxy/auth
configuration, or automatic retries. It verifies one DOCX, XLSX, or PPTX export,
limited to 12 MiB, against the exact expected size, Office package structure and
member CRCs. Standard input and decompressed ZIP sizes are bounded separately.
It creates an exclusive private directory, a source and separate working copy,
and a receipt containing hashes and relative paths. Existing or symlinked output
paths are held before network access. An interrupted receipt requires review;
reusing its directory cannot replay the transfer or overwrite files.
Every run starts with an `UNFINALIZED` marker. Its presence requires a hold even
when `receipt.json` says `VERIFIED_NEEDS_METADATA`; consumers must check both.
The marker is removed only after the final receipt has been synced. Finalization
I/O failure retains or restores the marker and attempts to save a held receipt.
If storage also rejects that write, persistence is unconfirmed and the run must
remain held for independent reconciliation.
Request-scoped filters suppress the HTTP libraries' URL and response-header logs
while preserving unrelated logging contexts. Verified byte hashes and expected
paths are checkpointed before either final file is committed, so a partial commit
can be reviewed without replay. Output I/O failures return a neutral hold.

Connection timeout is 10 seconds and socket-read timeout is 5 seconds. Every
received chunk checks a 30-second elapsed limit; ZIP verification checks that
limit too. These are operation timeouts and checks between reads, not a strict
wall-clock cancellation guarantee. The caller must close standard input after
the bounded reference object; input/header waiting is not an overall deadline.

Success is `VERIFIED_NEEDS_METADATA`, not archive admission or
proof of the assignment-time revision. Re-read source metadata, compare it with
the pre-export observation, verify both local hashes, then use the existing
archive checkpoint and seal workflow. The helper never promotes an archive,
changes Canvas or Google originals, or modifies a gradebook. Its controlled
offline transport tests do not establish a live connector-to-host integration.

Use Drive documents as teacher-authorized assumed template/key mappings until the
actual LTI attachment is confirmed. Store that provenance explicitly. Do not infer a
student's source document from a template ID, course title, or assignment code alone.

## QC and comparisons

`verify` checks completion, expected endpoints and details, hashes, counts, duplicate
identities, course identity, and paths. It also recognizes the earlier archive format.
`audit` checks assignment references, publication alignment, repeated module placement,
and published assignments outside modules. Findings are review candidates, not repairs.
An audit can exit successfully while reporting findings: inspect both `qc` and
`findings`. CLI exit code `2` means a returned QC/resource check failed or a proposal
conflicted; exit code `1` means the operation stopped with an error. A successful
command alone is not evidence that the course has no audit findings.

`diff` compares stable object IDs within shared endpoint scopes. Newly added courses
are `scope_added`; omitted endpoints are `scope_absent`, never mass deletions. A missing
object is `removed_from_snapshot`, not proof of deletion. Changed-field lists contain
no response bodies or student values. Top-level `url` and `html_url` fields, selected
timestamps, grading counters, and user lock state are excluded; original JSON is
retained. This normalization applies to every object type, so a page-slug-only change
in `url` is not reported. Inspect original page objects when checking page addressing.
Other fields, including LTI attributes, HTML, points, dates, and module positions,
are compared.
Signed course-image URLs can change when their access tokens rotate even if the
underlying resource is unchanged. Review the stable resource identity before
classifying such a field change as an instructional edit; do not copy signed URLs
into public reports.
Different endpoint include-options can appear as schema differences and need inspection.

Date overrides simply represent separate deadlines/availability for sections such as
A-day and B-day. They are normal and require no automatic cleanup. The mirror observes
them. A future schedule proposal must read exact override records before any edit.

Keep operational/identity files and teacher keys outside a general curriculum corpus.
OCR is a searchable derivative, not a replacement for the scanned page. Sparse alt text
is an accessibility review signal; it is not permission to rewrite source materials.

## Drafting a description change

```bash
.venv/bin/python scripts/course_mirror.py stage-description SNAPSHOT core ASSIGNMENT_ID local-draft.html local_gradebooks/course_mirror/proposals/unique-proposal.json
.venv/bin/python scripts/course_mirror.py check-proposal FRESH_SNAPSHOT local_gradebooks/course_mirror/proposals/unique-proposal.json
```

A proposal preserves the before-description, proposed HTML, source-object hash, and
point/publication/date/LTI fields. Its status is always `DRAFT_NOT_AUTHORIZED`.
`check-proposal` reports a match or conflict; neither authorizes a write, and a conflict
returns a nonzero exit code. Output files are exclusive-create, so a new proposal/report
cannot silently overwrite an earlier one. Raw HTML is untrusted content; do not open it
in an unrestricted browser that can run scripts or fetch remote resources.

The proposal baseline uses the entire original assignment object. Unlike `diff`, it
does not exclude volatile fields, so a timestamp or transport-field change can also
produce a conflict. Review the fresh object and prepare a new proposal when needed;
neither a baseline match nor a clean delta substitutes for fresh authorization.

The future write sequence is: teacher sees the exact diff → teacher explicitly approves
the targets and change → fresh GET baseline check → description-only authorized update
through a separate tool → readback of description and protected fields → durable receipt.
If the source changes, prepare a new diff and obtain approval for its final contents.
No writer has been built as part of this milestone.

## Validation

```bash
.venv/bin/pytest tests/test_course_mirror.py -q
.venv/bin/ruff check src/ tests/
.venv/bin/mypy src/
.venv/bin/pytest tests/ -q
```

Tests use synthetic data and mocked GETs. They cover hostile pagination, redirects,
unexpected endpoints, duplicates, incomplete capture retention, module-count races,
unpublished course rejection, tampering, meaningful deltas, proposal conflicts, and
resource path escape. A live GET plus saved-file verification proves connectivity and
capture integrity; it does not prove grading quality or student permissions.

## Private editable workspace (offline candidate)

A verified current-format snapshot can be materialized into a separate private
workspace. This retains the original manifest and endpoint JSON byte for byte in
`source/`. Every captured object has an editable `working/.../object.json`, with
HTML derivatives for assignment descriptions, syllabus, page bodies and
announcements. The index binds each derivative to its origin, course ID, endpoint,
object identity and baseline object hash. It never initializes Git; a deny-all
`.gitignore` helps keep private data out of commits.

```bash
.venv/bin/python scripts/course_mirror.py repo-create SNAPSHOT PRIVATE_DESTINATION
.venv/bin/python scripts/course_mirror.py repo-diff PRIVATE_DESTINATION --output PRIVATE_DRAFT_DIFF.json
```

This is `PARTIAL_CONTENT_ONLY`, because materializing cannot fill missing export
surfaces or refresh remote content. It does not download file bytes or linked
resources. The whole captured object remains available as JSON so unsupported
fields are preserved; editing a field outside the editorial draft allowlist
produces a review hold. IDs cannot be changed. Missing and extra files are holds,
never implicit deletions or creations. If HTML and JSON representations change
in different ways, the diff reports a conflict instead of choosing one.

`repo-diff` saves the exact before/proposed objects privately and prints aggregate
counts only. It emits `DRAFT_NOT_AUTHORIZED` even for a clean comparison. No apply,
push, export-job creation or Canvas writer is added. Any future reviewed publisher
must fetch fresh exact targets, verify the baseline, check approved protected
fields, apply only the specifically approved changes and verify readback. Source
captures observe an interval and cannot establish an atomic or lossless server
backup. Do not execute untrusted captured HTML in an unrestricted browser.

## Canvas file bytes (candidate)

`files-get SNAPSHOT PRIVATE_DESTINATION` retrieves exactly the Canvas file
inventory in that verified snapshot. It does not follow curriculum hyperlinks or
launch LTI. IDs determine local paths; uploader-controlled names remain in private
metadata. Raw bytes are retained as `content.bin` alongside their original file
metadata and MIME type. Each file has size, SHA-256, capture time and response ETag
when provided.

The FCPS download path is fixed to the selected file ID. HTTPS storage redirects
are admitted only through the exact observed FCPS account/cluster hostname bound
to that file ID, then the exact observed storage gateway, then its exact CDN
host. The gateway cannot skip the file-bound host, and the CDN cannot skip the
gateway. Every external request omits the Canvas bearer header; no S3/CDN domain
wildcard is admitted. The collector stops on access errors, unexpected hosts, more than six
GET hops, or a size mismatch. Each file is bounded to 100 MiB and each batch to
250 MiB; a larger batch requires a reviewed plan. Incomplete attempts retain a
durable receipt and cannot pass verification.

`assets-verify PRIVATE_DESTINATION SNAPSHOT` is offline and requires the separately
pinned, verified source snapshot. It compares the complete identity set, metadata
hashes, course scope, paths, sizes and captured byte hashes. A self-consistent
receipt cannot hide a missing or substituted inventory object. This is transport
and local integrity evidence, not proof of server-side atomicity or external-link
completeness. A top-level completeness receipt must bind the content snapshot,
file-assets manifest and editable derivative, and retain remaining gaps.

### Plan an incremental file refresh offline

```bash
mkdir -p local_gradebooks/course_mirror/plans
.venv/bin/python scripts/course_mirror.py assets-plan OLD_SNAPSHOT OLD_ASSETS CURRENT_SNAPSHOT --output local_gradebooks/course_mirror/plans/unique-plan.json
```

This compares two already saved, complete current-format content captures and
the verified file-byte archive bound to the old capture. It does not contact
Canvas or Google, load credentials, download anything or alter the inputs. The
new plan is private, exclusive-create and must be outside all three input roots.
Missing output directories are created privately after validation. Existing
outputs and symlink paths are rejected. Standard output contains aggregate
counts and byte totals only.

The planner requires POSIX secure-open support on macOS/Linux. Platforms without
the required no-follow/directory-opening capabilities stop with
`ASSET_PLAN_SECURE_OPEN_UNAVAILABLE`; they retain the existing mirror commands.

Every valid plan remains `REVIEW_REQUIRED` with `download_authorized: false` and
source admission `NOT_ESTABLISHED`. Decisions mean:

- `BASELINE_BYTES_REUSE_CANDIDATE`: the same course/file identity has verified
  old bytes, valid revision evidence and exactly identical metadata.
- `HOLD_METADATA_CHANGED`: any metadata differs, including timestamps or a
  download URL. This is uncertainty about reuse, not proof that bytes changed.
- `HOLD_VERSION_UNVERIFIED`: revision evidence cannot support
  reuse. A file ID, byte count or MIME type alone is insufficient.
- `NEW_IDENTITY_REVIEW_REQUIRED`: the current inventory contains a new identity;
  the plan authorizes no fetch.
- `OBSERVED_ABSENCE_NO_DELETE`: the identity is absent from the current inventory;
  the plan authorizes no deletion.

Malformed, legacy, incomplete, differently scoped or incorrectly pinned inputs
stop planning. A missing, modified or symlinked baseline file also stops the
complete-baseline comparison. An incomplete archive retained after an access
error cannot become a retry list or imply that unvisited files are newly added.

Planning retains the 100 MiB per-file and 250 MiB per-inventory byte limits.
JSON is bounded to 16 MiB per file and 64 MiB across the inputs, with at most
4,096 endpoint records per snapshot and 10,000 objects per endpoint/file list.
Larger inputs require a separately reviewed capacity change.

The plan pins the input manifests, preserves original download times and keeps
the captures' observation intervals separate. Rechecking local bytes costs disk
reads proportional to the archive size; it avoids trusting an old receipt alone.
Exact metadata comparison can hold harmless URL changes, trading some manual
review for stronger protection against reusing stale bytes. Captures still
observe intervals rather than an atomic server state. No plan establishes live
freshness, curriculum authority or teaching/grading admission. This command is
separate from `files-get` and does not plan submission ZIPs or Google exports.

The historical sources remain separate from current curriculum authority. Review
slides and study guides may be reused through an explicit teacher choice; the
current year's rewritten learning intentions are authoritative. Neither a clean
diff nor a complete file inventory substitutes for that choice.
