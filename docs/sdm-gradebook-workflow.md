# SDM Canvas gradebooks

Use this guide for the central FDHS Chemistry workbook, private score reviews,
and separately authorized Canvas delivery. See [goals and status](goals-and-status.md)
for current capabilities and next work. Source availability,
local installation, teacher approval and verified delivery are different states.

The general Canvas MCP supports Windows. This fork's separate local gradebook
worker/publisher requires POSIX file locks and private filesystem semantics;
its configured launcher and Desktop controls also require macOS Keychain.
Windows CI retains portable model, workbook and PIN logic, and explicitly reports
unsupported local-capability skips. The complete local-operation safety suite
runs on Linux. Windows support for these local gradebook and private-archive
operations remains unimplemented.

## Everyday use

“Update the gradebook” means refresh **Core GET** and **Adv GET** in the central
FDHS Chemistry workbook. The worker reads both courses from Canvas. The private
Canvas library retains a dated copy for file intake, audit and recovery. An
archive capture alone does not update the Sheet. When both are requested, verify
the workbook receipt and the library capture separately.

| Surface | What is available |
| --- | --- |
| This source tree | Protected GET-only worker, native EDIT review, Desktop/menu controls, private Canvas snapshots, export-based full sync, exact score preview/push, and a separately enabled comment lane. |
| Reviewed local installation | Only the configured tools and loaded worker mode are available. Verify installation, fresh READY and exact receipts before use. |

Source synchronization does not install controls, reconnect shared services or
verify their liveness.

For the reviewed GET-only installation, save and pause worksheet editing, keep the
Mac awake and online, and choose **Canvas Gradebook → Refresh both courses
(Canvas GET only)** once. Reload the workbook to load the repaired FDHS menu.
Require READY no more than 90 seconds old advertising GET_ONLY before requesting
work;
wait for that exact request's VERIFIED, finalized receipt and cleared queue
before editing again. A populated tab, successful request or READY heartbeat
alone is not completion. If the menu is stale, use the reviewed installed
**Canvas - Fresh GET** shortcut; do not run legacy workbench setup.

**Canvas - Review EDIT** makes a private comparison, not a push. Fresh GET
preserves every EDIT value, formula, feedback note, layout field and `_Sync!B2`.
New students or assignments can appear in GET without moving EDIT cells.
Additional EDIT coverage needs a separately reviewed append plan and complete
readback. Notes on EDIT are teacher staging, not delivered Canvas comments.

The workbook roles are Core/Adv GET, Core/Adv Edit, Student Info, Assignment and
Grader Proposals, plus hidden course Sync tabs. Exact bindings live in
`config/sdm-gradebook-workbooks.json`; names do not establish ownership. Preserve
reference tabs and permanent numbers.

### Edpuzzle exclusion

Routine EDIT staging and Canvas publication exclude Edpuzzle assignments.
An exception requires explicit teacher authorization for the exact Edpuzzle
assignment and action; general participation, batch or publication approval
does not supply that exception. Check assignment IDs when selecting EDIT
targets and reviewing the publication preview. Existing Edpuzzle values may
remain in read-only GET observations; preserve their scores and all holds.
This is an operator selection policy, not a claim that the generic publisher
automatically enforces an Edpuzzle filter. An authorized exception still uses
the normal source, target, teacher-review, confirmation and readback gates.

## Permanent PINs for local copies

`Student Info` is the shared identity authority: map `Email` to `Student Number`,
preserving four-digit text and leading zeros. Its name fields are `Canvas Name`,
`IC Name` and `Roster Name`; the historical `Student Numbers` layout is obsolete.
Use the registry-bound exporter for local copies. Never guess, regenerate,
renumber or recycle a PIN. Missing or conflicting joins remain held. See the
[Student PIN policy](STUDENT-PIN-POLICY.md); originals and private crosswalks stay
outside Git and public reports.

## Timing and freshness

These are separate source contracts, not one universal permission window:

| Mechanism | Source behavior | Boundary |
| --- | --- | --- |
| General MCP confirmation | Default 300 seconds | Process/request-bound; a token is not human approval. |
| Legacy score preview | 600 seconds; at most 25 changes | Exact review, one-use confirmation and fresh target checks. |
| Legacy comment preview | Default 600; configurable integer 600–1800 seconds | Future previews only; retain each existing operation's expiry. |
| Immutable score/comment batch grant | Default 7200; bounded to 600–28800 seconds | Bound to the exact manifest; chunk dispatch still checks source, target and grant. |
| Worker request / refresh plan | 600 / 300 seconds | Admission/dispatch freshness, not publication approval. |
| GET-only READY | No more than 90 seconds old in GET_ONLY | Readiness is not finalized completion. |
| Client or transport timeout | Specific to the client/transport | Neither approval expiry nor proof an interrupted write was unsent. |

See the [publisher ledger](../src/canvas_mcp/gradebook/ledger.py),
[batch publisher](../src/canvas_mcp/gradebook/batch_publish.py),
[general confirmation](../src/canvas_mcp/core/write_confirmation.py) and
[worker](../src/canvas_mcp/gradebook/worker.py) for those distinct contracts.
Preserve original history on expiry and determine whether anything could have
been sent. Reconcile possible sends through that operation's read-only recovery;
prepare a fresh preview only when the original history permits it. Never edit
expiry or clear claims to bypass uncertainty. A source setting or requested
change does not establish loaded configuration.

## Available tools

These belong to the separate gradebook connection, rather than the general
Canvas MCP server and its tool manifest:

| Tool | Result |
| --- | --- |
| `get_canvas_gradebook` | Complete private Canvas snapshot; aggregate counts. |
| `preview_gradebook_changes` | Fresh comparison and private HTML review. |
| `prepare_gradebook_refresh` | Export-based full-sync plan preserving pending drafts. |
| `verify_gradebook_refresh` | Before/after verification of that exact export-based plan. |
| `prepare_gradebook_push` | Exact review and expiring confirmation; no Canvas write. |
| `get_gradebook_push_status` | Durable aggregate operation status. |
| `reconcile_gradebook_push` | GET-only recovery; never resends. |
| `request_gradebook_get_refresh` | Queue one protected GET refresh for both courses. |
| `get_gradebook_get_refresh_status` | Inspect that request's durable aggregate preservation receipt. |
| `review_gradebook_edits` | Compare native EDIT proposals with fresh Canvas; save a private review. |
| `select_gradebook_review_batch` | Select up to 25 ready rows from an existing review, retaining its evidence time and holds. |
| `prepare_gradebook_score_batch` | Save an immutable private manifest of eligible score chunks from an exact review; no Canvas write. |
| `prepare_gradebook_comment_batch` | Save an immutable manifest of exact source-bound comment envelopes; no Canvas write. |
| `authorize_gradebook_batch` | Consume one exact manifest approval; sends nothing. |
| `execute_gradebook_batch_chunk` | Execute one bounded chunk under that existing grant and fresh target checks. |
| `get_gradebook_batch_status` | Inspect batch/chunk outcomes and remaining holds. |
| `revoke_gradebook_batch` | Revoke the batch grant without deleting its history. |

The four controller tools require the existing local worker configuration,
matching state store and explicit client allowlist entries. Missing controls do
not permit a workaround. They add no publication authority. A ready batch still
requires teacher review and the publisher's exact preview and confirmation.
The general connector's `ALLOWED_WRITE_TOOLS` does not replace this server's
separate grade/comment enablement and exact approvals.

### Local setup

For snapshots, local comparisons and generic historical status, use the explicit
[read-only profile](gradebook-read-only-profile.md). Its fixed three-tool surface
does not load private owner adapters or workbook/worker controls. Preserve an
existing reviewed connection rather than upgrading it as a health check.

Complete the [local release qualification](local-gradebook-release-gate.md)
in isolation first. For a separately authorized installation or upgrade, use
the clean, matching checkout named by `config/sdm-gradebook.toml.example`.
Keep a dirty operational overlay intact and defer installation until the
runtime owner reconciles it. At an idle checkpoint, run

```sh
uv sync --frozen --group dev --extra local-keychain
.venv/bin/python scripts/install_gradebook_connection.py --upgrade --release-evidence /private/path/release-evidence.json
```

If the Canvas connection is missing, run `scripts/Setup Canvas Connection.command`
interactively. It validates with GET and stores the token in macOS Keychain;
only the origin is saved in `~/.config/canvas-authoring/connection.json`.
The configured FCPS classes require `https://fcps.instructure.com` and confirmed
`manage_grades` permission. Never put credentials in tool arguments or worksheets.

The installer refuses missing or invalid evidence before touching the configuration.
A live snapshot with `.venv/bin/python scripts/sdm_gradebook_launcher.py --snapshot core`
is a separate authorized operation.
The installer requires an existing Codex configuration, backs it up privately
and refuses unknown customizations. Review paths in `config/sdm-gradebook.toml.example`.
Default installation does not enable publication. Reconnect only the affected
connection when needed. An available tool can also run through the CLI:

```sh
.venv/bin/python scripts/sdm_gradebook_launcher.py --call get_canvas_gradebook \
  --arguments '{"course":"core"}'
```

Preserve the canonical publication store, baselines, locks and operation history.
A separate isolated read-only store may retain its own snapshots and reviews;
it cannot resolve or reconcile operations from another store. Do not replace the
publication store with an empty directory. Changed bindings require a reviewed
new process at an idle checkpoint.

## Agent refresh protocol

Use the reviewed GET-only worker for routine freshness while preserving EDIT:

1. Save and pause worksheet edits. Require fresh READY in GET_ONLY mode and
   a clear queue; request `REFRESH_GET_BOTH` once through the menu, Desktop
   shortcut, `--get-only request` or `request_gradebook_get_refresh`.
2. Retain its request UUID. Inspect the same operation with `--get-only status`
   or `get_gradebook_get_refresh_status`; a local status alone is not liveness.
3. Require its complete native VERIFIED preservation receipt and `finalized: true`
   before resuming edits. `_Sync!B5` and B9 describe fresh GET, while B2 and the
   historical pending count in B10 remain unchanged.
4. Review proposals through `review_gradebook_edits` or **Canvas - Review EDIT**.
   Inspect the separate exact-ID coverage summary. New GET targets require a
   separately reviewed [EDIT append plan](gradebook-edit-axis-reconciliation.md)
   with durable preflight/readback; coverage warnings do not approve scores.

A pre-send HELD operation needs its saved cause repaired and an explicit
mode-correct `release-held REQUEST_UUID --confirm`, then fresh READY before a
new request. UNCERTAIN or any possible send permits reconciliation only, never
release or replay. Use the [worker runbook](sdm-gradebook-worker.md) for recovery.

### Export-based full sync

`prepare_gradebook_refresh` and `verify_gradebook_refresh` remain full-sync XLSX
tools. They do not preserve arbitrary EDIT helpers, notes or divergent axes and
are not a fallback for GET/EDIT shape differences or helper-formula holds. Keep
all editors idle; Sheets offers no compare-and-swap across read and batch update.
For a separately authorized, compatible full-sync operation:

1. Export the exact bound workbook as XLSX into the mode-0600 private inbox.
   Decode the raw export without printing student rows or signed URLs.
2. Resolve `_Sync!B2` to its immutable local baseline; call
   `prepare_gradebook_refresh(course, snapshot_id, workbook_filename)`.
3. Export again and call `verify_gradebook_refresh(..., phase="before")`.
   Stop on any changed input or expired five-minute plan.
4. Only with authorization for that exact Sheets operation, send the saved
   `batch_update` once. Do not recreate or replace the workbook.
5. Export again and verify `phase="after"`. Preserve both exports and the plan
   on failure; never blindly replay the batch.

`_Sync` means the bound course tab. XLSX checks mapped literal values/identities,
not native notes, formatting, protections or references. See the stronger native
checks in [the runbook](sdm-gradebook-worker.md). Full-sync pending proposals retain
their original baseline; achieved proposals resolve without another write.
Changed grading schema, removed targets or unsafe drafts hold the operation.

## Manual paper-credit reconciliation

Verify paper evidence before any proposal: the printed ledger/date, one active
identity/section join, the exact published points assignment and explicit credit
policy. Preserve excusals and equal or higher Canvas scores. Ambiguous marks,
identities or criteria remain held. A missing scan is not proof of no paper work,
and a check mark is not permission to invent a score. Save the private evidence
and target mapping; source acceptance and delivery need separate approvals.

The separately installed checklist score publisher handles a graded, posted
zero on a published points assignment when the teacher approves full credit
for the exact paper evidence. It preserves the observed null Canvas attempt
and submission timestamp. The private owner binds each target to one approved
review and rechecks the authenticated teacher, active enrollment, current
grade, protected fields and prior sends. Use the [exclusive owner profile](operational-source-boundaries.md#checklist-score-profile).

Use the course alias configured on the checklist connection. Preparation takes
the saved review ID. Confirmation, status and reconciliation take the ID of the
prepared operation.

| Command | Effect |
| --- | --- |
| `prepare_gradebook_push(course, review_id)` | Save the preview for one admitted review in the private ledger. This step sends no grade. |
| `confirm_gradebook_push(course, operation_id, confirmation_token)` | Submit the exact approved operation once. |
| `get_gradebook_push_status(course, operation_id)` | Read the saved receipt for the same operation. |
| `reconcile_gradebook_push(course, operation_id)` | Read Canvas and reconcile the private receipt for the original operation. |

If a send is uncertain, inspect its receipt and reconcile the original operation.
All four commands check that the release is active, including status and
reconciliation. Once a release is closed, its retained private receipt and audit
are the source for historical verification. The [November 25 qualification](goals-and-status.md#november-25-checklist-score-qualification)
records one such closure.

The private owner compares the independent Canvas readback twice, once against
the original observation and once against the final observation before sending.
Each comparison checks the approved score and verifies that posting state,
attempt and comments stayed unchanged. The preview URL in the submission and
every history entry must keep the same origin, course, assignment and recipient.
Both comparisons must agree on whether its version stayed fixed or advanced
by one. Canvas's `seconds_late` counter can increase if the change fits the
time between reads, a cached due date is present and neither observation has
a late-time override.
The native score receipt, both pre-send observations and the readback together
provide the audit record.

## Grade preview and confirmed push

Preview compares original, current Canvas and proposed values. Blank, decreased,
stale, excused, over-maximum and unsupported edits remain held. Preparation
also checks assignment visibility, grading periods, current submission, late
policy and unsupported group/rubric/anonymous/moderated/multipart contexts.
Formula cells and duplicate identities are never score proposals.

The default connection omits `confirm_gradebook_push`. A reviewed installation
needs both `--enable-push` and its explicit client allowlist entry. Each operation
still requires approval of the exact private preview:

1. Select up to 25 eligible changes. Quarantine held targets and resolve their
   causes separately; do not block independent ready targets.
2. Review the immutable operation and approve its exact scope. Its one-use
   confirmation expires after ten minutes.
3. Confirm once. Fresh checks run immediately before each PUT; durable
   `sending` precedes transport, and semantic GET readback establishes success.
4. A partial failure stops later targets. Inspect status and reconcile the same
   operation; uncertain targets remain locked. `observed_applied` proves the
   present result, not which actor wrote it.

These are the legacy single-operation controls. An approval of an exact reviewed
payload can cover its unchanged bounded delivery chunks; do not add another
project-level question for each chunk. Continue independent eligible operations
without releasing uncertain targets. Use only the supported publisher APIs and
their actual fresh checks, durable claims and tool confirmations.

A score match alone does not establish unchanged attempts, visibility or grading
context. A numeric/EX push sends no feedback and changes no posting policy.
Existing Canvas policy may make grades visible. Coordinate with other graders:
Canvas has no atomic conditional-write API, and readback cannot eliminate the
race between the final GET and PUT.

## Immutable batch authorization

The maintained batch APIs avoid asking the teacher to approve an unchanged
reviewed payload for every delivery chunk. They do not enable publication by
themselves or turn advisory scoring into teacher acceptance. Score/comment
channels still need their respective launcher flags and client allowlists; a
source merge does not install or activate them.

For an authorized installation update, add the matching batch client entries
with `.venv/bin/python scripts/install_gradebook_connection.py --add-batch-controls
--release-evidence /private/path/release-evidence.json`. Reconnect the affected
idle connection through its supported lifecycle after preserving existing
operations. The installer retains the existing `--enable-push`/`--enable-comments` settings.
Adding batch controls enables neither channel. Without channel enablement the
connection exposes preview/status/revoke controls, not authorize/execute. CLI
calls use the same six tool names with `scripts/sdm_gradebook_launcher.py --call`.

1. For scores, call `prepare_gradebook_score_batch(course, review_id,
   approval_seconds=7200)` on the exact private review. For comments, call
   `prepare_gradebook_comment_batch(course, proposals=[{filename,
   envelope_sha256}], approval_seconds=7200)` with the exact private envelope
   filenames/digests. Inspect the returned manifest and held cases privately.
2. Obtain any missing approval of that concrete manifest, then call
   `authorize_gradebook_batch(course, batch_id, confirmation_token)`. This
   consumes the approval token and records the grant; it sends nothing. Do not
   add a generic project-level approval before this concrete review.
3. Call `execute_gradebook_batch_chunk(course, batch_id, chunk_index)` for each
   pending chunk: at most 25 score targets or one exact comment. Unchanged
   approved chunks reuse the same grant. Each dispatch is single-use and still
   checks current source, targets, attempts, destination preimages and the grant
   before any write. Do not regenerate plans to hide substantive drift.
4. Inspect `get_gradebook_batch_status`. Held/uncertain targets stay quarantined
   while independent eligible chunks continue; reconcile possible sends through
   their original operation histories. Never replay a completed chunk or append
   duplicate feedback.
5. `revoke_gradebook_batch(course, batch_id)` stops later delivery without
   rewriting completed outcomes or clearing uncertain locks.

The grant defaults to two hours; preparation accepts 600–28800 seconds, bounded
to the reviewed task. Revocation, expiry or substantive drift prevents further
sends. This lifetime is distinct from the legacy ten-minute score token,
600–1800-second comment preview, worker request/plan freshness and client
timeouts. Do not edit an existing expiry to extend a grant; preserve original
history and prepare a new concrete review only when recovery permits it.

## Separately reviewed student comments

The maintained comment lane is disabled by default and separate from scores.
It is distinct from local EDIT staging and requires its own source-bound
proposal. `--enable-push` does not enable it. An exact comment proposal needs an
independently retained envelope digest and source/decision evidence; actual
append also needs `--enable-comments`, the client allowlist and exact approval.

Use `prepare_gradebook_comment_push` for preview,
`confirm_gradebook_comment_push` once for delivery, and
`reconcile_gradebook_comment_push` for GET-only recovery. Store proposals in the
private inbox; pass filenames/digests, not student rows. The supported categories
and complete fictional schema remain in the
[baseline contract](https://github.com/sirdanielm/canvas-mcp/blob/d0794b247df2b865150c4805d816b9075768ae92/docs/sdm-gradebook-workflow.md#separately-reviewed-student-comments).

The launcher option `--comment-approval-seconds 1800` gives future comment
previews a 30-minute approval window. The default remains 600 seconds; accepted
values are 600–1800. Preview results report the actual durable `expires_at`
Unix timestamp. This option changes neither request timeouts nor the 600-second
score-push window. Existing operations retain their original expiry. After
expiry, prepare a fresh review; never reuse an old token. Activate launcher
changes through the host's supported server lifecycle controls.

Confirmation holds changed identities, attempts, source bytes or grading context.
It sends only approved text, non-group intent and the uploaded attempt when
applicable; paper work never acquires an invented upload attempt. Readback must
match the response-linked comment ID, exact author/body and protected state.
A lost reply remains uncertain or becomes independently `observed_applied`;
neither permits re-appending. Preserve consumed tokens and historical claims.
Current comment absence does not prove an old request was never sent. Score
parity, worksheet notes and a successful GET refresh do not verify feedback.

Private comment receipts record observed `updated_at`, `posted_at` and
`seconds_late` changes, preserving field presence and native value types. Normal
send readback compares against the fresh send preflight; GET-only reconciliation
records the original preview as its comparison baseline. These observations do
not relax acceptance, dedupe or protected-score checks, change existing operation
expiries or consumed tokens, or authorize a resend. Source qualification,
installed-runtime adoption and verified live delivery remain separate evidence.

### Owner-configured text-only releases

Maintained source also supports a separate, opt-in surface for already reviewed
owner releases: `prepare_submission_comments`, `confirm_submission_comments`
and `reconcile_submission_comments`. The trusted owner supplies the exact release
map or factory and its synchronous current-source/authority check. The launcher
requires the pinned private owner adapter and `--enable-comments`; the client
allowlist must also expose the tools. A factory returning `None` leaves this
surface disabled while read tools remain available; empty/invalid release maps
or failed initialization hold startup. This source capability does not establish
installed exposure.

Tool arguments select an existing release ID and its plan/operation; they cannot
supply a raw body, target, grade, rubric, private path or transport. Preparation
uses Canvas GET only; when work remains it records a private plan and permanent
claim. An already-satisfied release retains a `NO_OP` receipt. Confirmation requires
the exact independently reviewed and authorized plan digest plus its one-use
token. The existing protocol rechecks current authority, source, attempt and
protected state, sends text only and verifies readback. It introduces no retry or
token renewal. Reconciliation uses Canvas GET only and may update private receipts;
it never resends or clears uncertainty to permit another append.

These tools are absent from the fixed three-tool read-only profile and do not
replace the legacy inbox-envelope route above. See the
[registration and tool contract](../src/canvas_mcp/gradebook/text_comments_mcp.py),
[private owner configuration](operational-source-boundaries.md#owner-policy) and
[controlled owner-surface checks](../tests/test_text_comment_fresh_completion.py).

## Private artifacts and recovery

### U3 feedback prepared for later comment delivery

`UNIT3_FEEDBACK` uses the existing comment-only publisher and its exact preview,
approval, one-use operation, protected-state comparison and independent readback.
It does not use a score push or the Unit 2 compact-feedback formatter. Preserve
the canonical U3 feedback text; never generate it from a summary or a numeric
total. Commenting can affect visibility under Canvas's existing posting policy,
so the final current-state review must check that policy too.

For offline preparation, `stage_u3_feedback_export.py` consumes only an explicit
closed JSON export on stdin, with the export owner's exact byte hash:

```sh
python scripts/stage_u3_feedback_export.py \
  --expected-sha256 <exact-private-export-sha256> \
  --output-dir <new-private-output-directory> < <private-export.json>
```

The input contract is `CANVAS_U3_FEEDBACK_STAGING_INPUT_V1`, with a `cases` array.
Every case supplies the genuine `U3_EXACT_RETENTION_V1` envelope, matching Review
findings, original producer file reference, and final exact-store/projection
source references. Optional `feedback` retains exact full text, the decision
digest, criterion/observation JSON pointers and full-response file references.
An optional `target` retains exact origin/course/assignment/student/attempt and
submitted time. Missing feedback or target stays held; do not infer a join from
packet labels or copy an unrelated legacy feedback grid.

The tool writes only an immutable private receipt and prints aggregate metadata.
It preserves case order, incomplete cases and original text, creates no publisher
inbox proposal/token and performs no Canvas/Sheet/network action. All results
remain `HELD_UNAPPROVED`. Private receipt writing requires POSIX ownership and
directory-fsync support; unsupported platforms hold before creating output.
Pure closed-export validation remains portable. The native owner's final pinned source/commit and
response verification, actual identity/attempt, distinct QC, teacher comment
acceptance and fresh Canvas posting-state checks are separate prerequisites.
Python's staging digest is not the Apps Script producer's record hash. Candidate
source pins or a saved approval flag do not authenticate a native result.

`stage_comment_connection.py` separately prepares a **disabled** comment-only
connection proposal from explicit injected configuration and source/runtime/
state/owner metadata. It neither reads ambient settings nor installs, reconnects
or starts a server. Default proposals omit confirmation; even explicit
confirmation review leaves the proposal disabled. Actual operator adoption must
preserve the original durable state/history and current reader/runtime bindings;
never replace an unknown wrapper default with a guessed state directory.

Keep `local_gradebooks/` ignored: directories 0700, files 0600. Preserve snapshots,
reviews, exports, receipts and the FULL-synchronous ledger. Never clear uncertain
rows or locks to permit another send. Report aggregates only. Bootstrap scripts
do not provision the combined workbook or repair ownership mismatches.

## Validation

Use fictional controlled transports; no real student write is needed to test:

```sh
.venv/bin/python -m pytest tests/ -q
.venv/bin/ruff check src/ tests/
.venv/bin/mypy src/
node --test tests/gradebook_menu_overlay.test.mjs
```

On POSIX, run `python -m pytest -q tests/test_gradebook_stdio_command.py` to test
the gradebook server over MCP stdio against an in-process mock Canvas transport.
The test verifies one score write and one comment write at the fictional
destination. It restarts the server to verify readback and checks that replaying
consumed confirmations adds no writes.

For the separate checklist path, run
`python -m pytest -q tests/test_gradebook_checklist_registration.py tests/test_checklist_score_readback.py`.
These fictional tests cover profile admission, activation withdrawal, exact
target routing and protected readback, including allowed preview URL changes.

Tests, source synchronization and old activation receipts do not establish live
READY, fresh source, teacher approval or delivery. Preserve the exact result of
failed/incomplete verification rather than substituting an older clean receipt.

## LocalGrAss proposal routes

The [capture contract](grass-capture-contract.md) joins exact Canvas scope and
permanent PINs through a producer-bound private receipt. Canvas submissions and
teacher-folder/paper evidence retain their source and policy bindings through
review. A paper reassessment label never supplies a Canvas upload attempt.

The authenticated Unit 1 teacher-decision-to-EDIT route is source-accepted and
has a completed local canary. Genuine authenticated acceptance, exact selection,
current source/attempt checks and complete native preservation remain required
for a new case. Retain the completed plan and receipt; do not repeat its send.

The distinct retained-proposal route can stage a source-verified summative score
and full feedback as **UNAPPROVED** before academic acceptance. It uses explicit
proposal configuration through the existing owner factory and preserves saved
teacher decisions/drafts, target/preimage checks and one-shot history. See
[retained unapproved pairs](teacher-edit-transfer.md#retained-unapproved-score-and-feedback-pairs).
This route creates no teacher acceptance and grants no Canvas delivery authority.

Ordinary participation can enter central EDIT as an **UNAPPROVED** draft before
final teacher acceptance. The receiver is maintained portable source; its private
reader and owner dependencies retain explicit source pins and separate installed
qualification. It reuses the existing owner, locks and history;
its source, reader, provider and exact-target admission remain scoped. Source
advisory status stays advisory. An already-satisfied target requires no write.

GrAss summative work retains score and full feedback together. Ordinary
sdmGrAss participation has outbound policy **SCORE_ONLY**; internal analysis and
local provenance notes do not become Canvas comments. A ready draft still needs
fresh Canvas comparison and exact final teacher approval before delivery.

Use the [teacher EDIT guide](teacher-edit-transfer.md) for the current contracts,
[integration boundaries](grass-workflow-integration.md) for owner responsibilities,
and [current goals](goals-and-status.md) for the next work. Broader rollout,
installation and score/comment publication each require their own evidence.

## Historical reference

Earlier workbook migration details, activation diaries and superseded prototype
limitations remain in the
[fixed previous guide](https://github.com/sirdanielm/canvas-mcp/blob/16b06b5151c3595b043cb300e963b7de448ca738/docs/sdm-gradebook-workflow.md)
and private owner receipts. They establish neither current inventory nor service
liveness and do not replace the procedures above.

## Private owner composition

See [operational source boundaries](operational-source-boundaries.md) for pinned local owner adapters, explicit canonical state roots, typed-capture output limits and optional native integration checks. Missing private configuration holds its write scope while independent read tools remain available.
