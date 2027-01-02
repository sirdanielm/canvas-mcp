# Goals, methods and current work

The aim is dependable grading support that saves teacher time while preserving
original evidence, academic policy and teacher control. This page owns the SDM
agenda and capability summary. Linked guides own procedures. The operator’s
current request determines the work. d0t records handoffs and coordinates
with the original owners. Queue entries are historical records. Detailed case
history, spending, installed pins and readback receipts stay private.

## Priorities

The [seven engineering milestones](https://github.com/sirdanielm/LocalGrAss/blob/main/docs/architecture/grass3/README.md) define the shared product
direction. Current priority is the existing GrAss provider replacement and
real send/restart proof; Canvas MCP continues as the source/attempt and
separately approved delivery owner, not a competing reader or grader.
For milestone 7, verified student/assignment/attempt records and selected
results must support every aggregate. Keep Infinite Campus official for
semester reporting; Canvas remains authoritative for its submission/attempt
and posted Canvas records. Preserve exact existing decisions/readbacks.


Continue proving the Unit 2 Sheet and local grading routes, advancing Unit 1
and CER under their own source, form and policy contracts, and continuing
formative intake and participation review. Work can proceed
independently when its required evidence and authority are available; the user's
current direction sets priorities. Reuse valid saved results and record genuine holds.

Make the retained private Canvas library the known discovery point for new
formative scans and electronic test submissions. Join curriculum metadata on
verified `course_id + assignment_id`; keep course assets, submission evidence,
gradebook exports and generated previews distinct. Preserve retained originals,
capture history and recorded hashes. Respect the [attachment retention
hold](../OPERATOR-MANUAL.md#download-submission-files) when bytes are absent. A
newer partial capture must not replace the last capture accepted as complete
within its recorded Canvas scope.

For each grading route, bind evidence to the source, physical attempt, form and
policy; preserve supported score and feedback, and verify the receiving result.
A prior canary is evidence for its own case, not proof of another route.

### Local pipeline autonomy — November 15, 2026

The first development goal is a reusable local image/PDF pipeline that runs
from scripts and assignment profiles. Prove a fresh Unit 3 packet from intake
through literal reading, policy-bound draft feedback and receiving receipts,
then qualify Unit 2, Unit 1 and CER 3.1e profiles. Each profile binds packet
grouping, form/page geometry, identity, key or rubric, policy and destination;
loose images need an explicit grouping rule. Preserve originals and record
each stage's completed, held or unattempted state so unchanged replay reuses
evidence without duplicate receiving rows.

Printed OCR, MC mark detection, handwriting transcription and scoring need
separate evidence. A missing transcript is not a blank, and a replay of saved
answer rows does not prove autonomous reading of fresh scans. LocalGrAss owns
the local intake, optical reader and private review tools. GrAss owns the
standalone non-Canvas Sheet pipeline. sdmGrAss owns the Canvas assignment sheet
graders and fleet. CanvasMCP owns retained Canvas intake, exact destination
bindings, protected EDIT/Canvas delivery and readback. Standalone Drive intake
does not depend on Canvas or on imported LocalGrAss evidence. Each route must
be qualified separately. This changes no installed pin, provider budget or
classroom authority.

New model work is eligible only when Canvas is ungraded **and** no applicable
successful durable model result exists. Eligibility alone does not clear source,
policy, tool or spending limits. Apply the timing rule for the specific route.
For the official Canvas formative worksheet sweep, the November 24 operator
policy measures 24 elapsed hours from that section's class start and also
requires original capture timing and all expected distinct pages. Preserve
any separately bound 15-minute participation window in its own workflow.
Retain Edpuzzle exclusions and teacher decisions. Numeric `0` and `EX` are meaningful states, not missing evidence.
Keep **all published Canvas grades unchanged** unless the exact change is approved.

### Proposed layered intake — retained November 14, 2026

The retained November 4 design proposes reusing saved results and downloaded
originals before new interpretation. For formative intake, authentic image
creation metadata and an issued-page map could support an initial timing and
page-count check, followed by local inspection and then eligible unresolved
model review through a separately qualified Apps Script route. Record the exact
timestamp field, value, timezone and provenance; filesystem download/copy times
and Drive upload times do not establish original image creation. Bind the timing
anchor, expected pages and applicable credit rule before any automatic award;
missing or conflicting evidence remains unresolved for the next qualified layer.

For tests, explore local MC mark detection separately from handwriting OCR,
with issued-form/page alignment and ambiguous marks held for review. Save each
layer's evidence, result, reason and dependencies in the existing cache/journal
so continuation reuses completed work. These are design proposals: neither local
mark-detection accuracy, a live split with selected FRQ OCR, nor a metadata-only
participation policy is established. NO_MODEL inventory does not authorize new
interpretation, model spending or grade publication.

## Grading flow

Both intake lanes—Canvas and teacher-folder/paper evidence—retain original bytes
and provenance. Bind source, identity, assignment, form and policy to the actual
physical attempt; observe any Canvas attempt independently. A paper reassessment
label never supplies a Canvas attempt number.

| Work | Review and local staging | Canvas delivery |
| --- | --- | --- |
| Formative participation | Current evidence join → source-bound participation proposal and private analysis → QC → UNAPPROVED central EDIT draft and readback | Separate fresh comparison and exact approval; **score-only** under the existing policy |
| Summative results | Literal reading → policy-bound scoring and canonical itemized feedback → qualified accepted-decision or unapproved-proposal EDIT route and readback | Separate score and full-feedback permissions, durable intents and independent readbacks |

Staging an ordinary draft creates neither teacher acceptance nor publication
authority. Participation analysis is private, not a student comment. Score parity
does not prove feedback delivery. Retain readable feedback when the numeric total
is held; do not coerce it into an accepted numeric pair. A feedback-only EDIT
route requires its own actual qualification.

## Source and installed capability

| Capability | Evidence and limit |
| --- | --- |
| GET-only gradebook refresh | Source preserves EDIT content and original Sync baselines. Operation-specific heartbeat, finalized receipt and complete readback are required; a merge is not current worker readiness. |
| Course content and retained submission discovery | The [course mirror](course-mirror.md) captures teaching metadata. The separately installed private archive retains submission files and accepted-capture receipts; [LocalGrAss lookup](grass-workflow-integration.md#retained-canvas-submission-library) returns aggregate candidates for exact assignment IDs. Neither capture nor discovery establishes per-case admission, current eligibility or provider-only coverage. |
| Unit 1 decision to native EDIT | Source-accepted composition and one retained local canary. Keep its receipt; never replay that operation or treat it as Unit 2 proof. |
| Retained unapproved score/feedback pairs | Maintained authenticated composition has joined synthetic coverage. Installation, exact-case admission and real destination readback remain separate. |
| Canvas-primary advisory and current-attempt comparison | [Source-owned EDIT composition](teacher-edit-transfer.md#canvas-primary-advisory-source) has fictional regression coverage. Primary confirmation stays disabled; stale-zero comparison is unapproved and score-only. The U3 helper qualifies a destination only. Private owner installation, academic admission and native readback remain separate. |
| Offline proposal preview | The [UNAPPROVED preview library](unapproved-proposal-preview.md) retains exact source/identity/attempt bindings, lane policy and documentary holds. It constructs no client, registers no live caller and stages/publishes nothing; private adapters and installed parity remain separate. |
| Portable operational source | Owner-policy injection, bounded typed capture and Unit 2 proposal helpers have fictional transport/contract coverage. [Private runtime composition](operational-source-boundaries.md), native dependency pins and installed adoption remain separate. |
| Ordinary participation receiver | Reusable receiver and owner/executor integration are maintained source from [PR52](https://github.com/sirdanielm/canvas-mcp/pull/52). Native reader pins, private owner/provider bindings, installation qualification and exact-case admission remain separate. |
| Canvas score/comment publishers | Distinct approval, durable-intent and readback gates; local EDIT is not Canvas publication. |
| Unit 3 feedback export staging | Offline validators and the explicit stdin CLI retain exact source order, native seals and held cases in private unapproved receipts. Missing source authentication, producer closure, QC, teacher acceptance, current target/attempt and supported comment-profile adoption remain separate holds. No publisher envelope or confirmation token is constructed by staging. |
| Runtime identity and read-only access | The November 15 protocol qualification covered 52 authoring tools and three gradebook tools in its fixed read-only profiles. Check the current loaded registry and exact runtime for each connection. The dedicated gradebook [read-only profile](gradebook-read-only-profile.md) omits refresh coordination. |
| Curriculum authoring profiles | Maintained source provides [prepared draft content](draft-content-foundation.md) and [scoped module authoring](module-authoring-profile.md). Each profile has its own operator admission and tool list. Exact publication approval and readback apply to the supported module publication effect. |
| Older accepted-pair RELEASE prototype | Offline and unconnected; separate from the native EDIT routes. |

### November 11 source alignment

Maintained source includes gradebook menu/status clarity
([PR63](https://github.com/sirdanielm/canvas-mcp/pull/63)), read-only local journal
status ([PR64](https://github.com/sirdanielm/canvas-mcp/pull/64)),
retention of absent students during sparse EDIT expansion
([PR65](https://github.com/sirdanielm/canvas-mcp/pull/65)), and upstream v1.17.0
validation, strict course resolution and rubric protections
([PR66](https://github.com/sirdanielm/canvas-mcp/pull/66)). LocalGrAss retained
submission lookup is merged in
[PR88](https://github.com/sirdanielm/LocalGrAss/pull/88).

The later November 11 runtime qualification deployed the reviewed GET-only
worker with verified live source digest, fresh GET_ONLY READY, clear queue and
zero unresolved operations. Both fixed read-only MCP profiles passed actual
initialize/list-tools qualification. Native clients have partially adopted the
new runtime; older active clients were preserved for supported reconnects.
Menu deployment remains separate and unverified by that work. Keep exact pins,
accepted capture IDs, coverage gaps and runtime health evidence in the private
operator receipts. These are dated observations; recheck current bindings and
readiness before an operation.

Earlier dated source milestones and their qualifications remain in the
[November 3 snapshot](https://github.com/sirdanielm/canvas-mcp/blob/3a57c661fceab33f587e10f17e7161e4dad2bc70/docs/goals-and-status.md).
Use current source and private receipts for present status.

### November 15 source and runtime alignment

Maintained source includes upstream 1.18 promotion
([PR72](https://github.com/sirdanielm/canvas-mcp/pull/72)), subsequent upstream
improvements and bounded latest-startup diagnostics
([PR74](https://github.com/sirdanielm/canvas-mcp/pull/74)), and offline held Unit 3
feedback export staging
([PR75](https://github.com/sirdanielm/canvas-mcp/pull/75)). The local intake and
shared-owner priorities above were aligned in
[PR73](https://github.com/sirdanielm/canvas-mcp/pull/73).

The separately qualified November 15 installation retained the fixed 52/3
read-only profiles. Its GET-only worker cutover verified the actual startup
digest, an advancing READY heartbeat, a clear queue and zero unresolved
operations. These are dated installation observations, not a current health
check. Native clients can retain older qualified runtimes until supported
reconnection. Keep exact pins, current process/queue observations and recovery
receipts in the private operator record. Source staging still establishes no
producer closure, academic admission, teacher acceptance or comment/publication
authority.

### November 24 source and runtime alignment

The maintained fork incorporates upstream source version 1.19.0. It includes prepared
draft assignments and module items ([PR #79](https://github.com/sirdanielm/canvas-mcp/pull/79)),
scoped module edits and a separate publication gate
([PR #80](https://github.com/sirdanielm/canvas-mcp/pull/80)), and
[authoring profile routing](sdm-canvas-authoring-workflow.md#choose-the-authoring-profile).
The GET-only refresh repairs
([PR #82](https://github.com/sirdanielm/canvas-mcp/pull/82) and
[PR #86](https://github.com/sirdanielm/canvas-mcp/pull/86)) preserve the protected
EDIT contract and verify formatting across newly allocated single-column tails.

Local November 24 worker evidence matched the source and interpreter recorded
at the GET-only worker's startup and found zero unresolved local operations.
A separate finalized operation on November 24 verified Core GET and Adv GET
in the central workbook. Its receipt recorded a clear queue and zero Canvas
writes. Check the current queue, heartbeat and the new operation's receipt
when verifying a later refresh. Other MCP profiles and the classroom menu have their own qualification
records. Maintained 1.19 source defaults standard stdio and HTTP connections to
read-only when the write allowlist is unset or empty. Configure only the approved
tools before updating an affected connection and verify its loaded registry.
This source integration does not change the recorded worker, private writer,
authoring profiles or classroom installations; each retains its own adoption
and operational evidence.

The November 24 formative worksheet policy also specifies visual review when
the timing rule cannot establish full participation. Verify the assigned
worksheet and a visibly filled name field without transcribing or comparing
the name. Count each required prompt with visible handwriting once. At least half earns full credit. Some
handwriting below half earns the existing half-credit floor. Preserve unknowns
when the evidence is obscured. The operator's revised private sweep candidate
passed fixture tests. Adoption requires verification in the actual sweep.

### November 25 checklist score qualification

[PR #89](https://github.com/sirdanielm/canvas-mcp/pull/89) added the exclusive
checklist score profile and its protected readback verifier.
[PR #90](https://github.com/sirdanielm/canvas-mcp/pull/90) carried the same
capability to the installation-compatible branch. The local qualification
verified 11 closed score receipts against 22 retained Canvas observations.
The operator closed that publisher after verification and qualified the
installed verifier to audit the retained evidence.
[Paper-credit workflow](sdm-gradebook-workflow.md#manual-paper-credit-reconciliation).

### December 1 maintenance review

Fork `main` includes the November 27 checklist procedure and source
clarifications through [PR #93](https://github.com/sirdanielm/canvas-mcp/pull/93).
The installation-compatible branch carries the checklist package from
[PR #90](https://github.com/sirdanielm/canvas-mcp/pull/90). Use the selected
profile's installation record for the actual source and reviewed capabilities.
A source revision can be available before a client reconnects to it.

Two source changes merged into fork `main` on December 1, 2026. The
[formative posting verifier](https://github.com/sirdanielm/canvas-mcp/pull/94)
checks saved Canvas observations and replays private receipts offline. The
[operator manual](../OPERATOR-MANUAL.md#verify-a-full-credit-formative-score-after-import)
describes the evidence and command. The
[null grade flag fix](https://github.com/sirdanielm/canvas-mcp/pull/95)
preserves course-grade calculation when Canvas sends an optional flag as
null. The running GET-only worker and dedicated read, authoring and writer
profiles retain their separate source pins and installation records.

### December formative source and operator boundaries

The [formative posting verifier](../OPERATOR-MANUAL.md#verify-a-full-credit-formative-score-after-import)
reads already staged records and saved observations. It does not create a
recommendation, stage a score or publish to Canvas. The
[writer closeout check](repository-maintenance.md#ordinary-writer-closeout-check)
checks reviewed local inputs; its source and fixture results do not establish
that an installed writer was changed, is currently ready, or may be used.

For native formative review, start with the accepted archive and the exact
assignment/attempt and original-file binding. Treat missing grader Sheet
enrichment as unavailable evidence, not as absence of work. An actual
source, worksheet, or ownership conflict remains a hold. Distinguish an
assignment with verified Canvas SpeedGrader ownership from one graded in
Google Assignments; an external-tool tag alone does not select either route.
For Google-managed work, the exact instructor turn-in and versioned original
inventory require independent proof. For each required printed prompt, keep
confirmed handwriting, verified no qualifying mark, and unresolved separate.
OCR non-detection is not a verified blank. A header warning is not itself a
handwriting judgment; actual ownership conflicts still require review.

The [formative intake procedure](grass-workflow-integration.md#formative-review-evidence)
describes the evidence checks. The installed operator and its receipts determine
which stages ran for a specific capture.

### December 14 installation checkpoint

The local deployment used [merged source `59234f7`](https://github.com/sirdanielm/canvas-mcp/commit/59234f76a3a532a0f486bd4e44ba9a4659e52e67).
A fresh host verified all eight configured profiles. The separate archive
status service retained its own implementation. The scheduled downloader
verified an existing capture offline, and the GET-only worker produced two
advancing ready heartbeats. The operator retained the private launchers and
bindings. The optional macOS templates remain a separate installation choice.

Some existing Desktop connections still used earlier releases at that check.
Verify [process ownership and adoption](repository-maintenance.md#mcp-process-ownership-and-adoption)
after an idle restart. For a new session, use the
[write-disabled connection check](../CANVAS-MCP-RELIABILITY.md#safe-cold-start-check).
These checks establish neither a new scheduled run nor delivery of a grade
or comment. Verify those outcomes from the relevant operation receipts.

### December 17 source checkpoint

[Gradebook pagination and comment checks](https://github.com/sirdanielm/canvas-mcp/pull/122)
and [operator guidance](https://github.com/sirdanielm/canvas-mcp/pull/123)
landed on December 15. [PR 124](https://github.com/sirdanielm/canvas-mcp/pull/124)
preserved score-only EDIT selections and added support for pinned catalog
helpers during [offline Unit 2 replay](operational-source-boundaries.md).
[PR 125](https://github.com/sirdanielm/canvas-mcp/pull/125) brought
`feature/sdm-authoring` to the same file tree as fork `main` at `317a7c3`.
The branches retain different histories. Verify each installed profile
separately before relying on these fixes.

### Paused work orders

[PR 126](https://github.com/sirdanielm/canvas-mcp/pull/126) recorded the
[upstream integration and educator tool plan](../CANVAS-MCP-WORK-ORDER.md).
The earlier trial merge identified 30 conflicted paths and left the fork
and upstream separate. Start order 1 only on a new operator request.

The proposed GrAss 3.0 fixture in order 4 covers overlapping evidence and
an interrupted delivery receipt. The academic owner reconciles one result
per learner and attempt. Canvas MCP protects teacher decisions and checks
the destination before any retry. Record fixture results, installation
and destination readback separately.

## Next work and ownership

| Lane | Owner and next proof |
| --- | --- |
| Unit 3 test grader: next after maintenance | Existing source, local-tool and receiving owners prove the functioning pipeline with qualified real intake, saved-stage reuse and destination readback. Retain each actual source/form/policy/identity/attempt hold. |
| Unit 2 Sheet/menu and local tools | Original domain and tool owners prove each route with a real bound case; the sole EDIT writer retains complete score/feedback readback. |
| Unit 1 and CER | Reuse qualified components and saved stages with each assignment's own source, form and policy; source installation in another lane does not prove this route. |
| Private Canvas library and curriculum joins | Canvas owner verifies captures, retained bytes, reuse and accepted-capture promotion. LocalGrAss owns aggregate assignment lookup and downstream intake; curriculum joins use verified course/assignment IDs. |
| Formative intake and participation | CanvasMCP admits archive/attempt and grading route; sdmGrAss supplies optional Sheet enrichment; LocalGrAss supplies qualified local evidence. Keep protected holds and reuse exactly bound prior results. |
| Target integrity and delivery | Canvas owner preserves GET/EDIT, teacher fields, attempts and once history; resume the [transfer sequence](teacher-edit-transfer.md#activation-agenda-and-restart-sequence) at its first unfinished gate. |
| Coordination | Follow the current request and the [integration ownership guide](grass-workflow-integration.md). Keep past queue entries for recovery. They never trigger automatic refill or dispatch. |

Use the [Unit 2 domain contract](https://github.com/sirdanielm/GrAss/blob/main/docs/UNIT2_TEST_GRADING.md)
for forms, keys and policy, [integration boundaries](grass-workflow-integration.md)
for ownership, and the [documentation map](documentation-map.md) for procedures.
Spending amounts and expiries belong in the operational ledger; uncertain
spending is not cleared or available headroom.

## Evidence and recovery

Source merge, installed binding, scientific QC, teacher acceptance, EDIT readback
and Canvas score/comment delivery are separate facts. Reuse valid authorization
and unchanged qualification within their actual scope; no generic per-stage
project confirmation is added here. Actual tool/security/data gates still apply.

Quarantine only affected cases or genuinely shared resources and continue
independent eligible work. Preserve teacher fields, higher-grade guards,
original baselines, failed reads and all completed/uncertain operation histories.
Reconcile a possible send through its original history. Do not replay or rekey
a completed or uncertain operation; use the applicable recovery path.
The newest failed or held evidence cannot be replaced by an older clean receipt.

Keep the detailed [prior agenda](https://github.com/sirdanielm/canvas-mcp/blob/5f9f0ee41252556654b3c26d8c4bb0e83520543b/docs/goals-and-status.md)
and the [October 31 status](https://github.com/sirdanielm/canvas-mcp/blob/113727e58a198fdcee35dacd4d48d9a131f5de5e/docs/goals-and-status.md)
as fixed history, including its unavailable diagnostic response and then-open
source reviews. Keep private owner receipts dated as well. They are not current queue counts,
service health or permission to resume. Public documentation contains no student
identities, private source links, credentials or receipt bodies.
