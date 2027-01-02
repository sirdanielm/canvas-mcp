# SDM Canvas authoring workflow

This guide records the operating contract for the local `canvas-authoring` MCP connection. It covers curriculum authoring and course organization. Student submissions, grading and messaging remain outside this connection's tool allowlist.

## Authority boundary

- Never publish an assignment, module item or module unless the teacher explicitly authorizes that exact publication.
- Creating and editing unpublished drafts is allowed when requested.
- Reuse an existing authorization for unchanged target/content/visibility. A
  complete request to assemble unpublished drafts needs no additional plan
  approval. Resolve exact IDs and reconcile existing objects before creating;
  reuse IDs and inspect uncertain creates before retrying.
- Treat assignment publication, module-item publication and module publication as three separate states.
- Keep general TypeScript execution disabled. It can bypass the MCP server's normal write controls.
- Do not read or write student, submission or grade data during curriculum-authoring work.

The local Codex configuration is the practical capability boundary. `config/sdm-authoring.toml.example` exposes only course, assignment, rubric and module tools. It excludes grading, messaging, enrollment and generic code execution. Canvas account permissions remain the ultimate server-side boundary.

For bank-backed unit quizzes, use the separate [unpublished quiz
profile](quiz-authoring-profile.md). Its permissions, receipts and readback
stay separate from the module authoring connection.

## Local setup and connection checks

From the repository root on macOS:

```sh
uv sync --frozen --group dev --extra local-keychain
.venv/bin/python scripts/sdm_canvas_launcher.py --setup
.venv/bin/python scripts/sdm_canvas_launcher.py --check
.venv/bin/python scripts/sdm_canvas_launcher.py --verify
```

Setup uses hidden terminal input, verifies the proposed credential with one GET,
and only then stores it in macOS Keychain. A rejected replacement preserves the
previous credential. `--check` only checks local configuration and credential
availability; `--verify` makes one GET to confirm authentication. Neither proves
permission to perform a particular course operation.

Use `config/sdm-readonly.toml.example` for the nine course-content readers, or
`config/sdm-authoring.toml.example` for the 20 authoring tools when authorized.
Adapt the examples' absolute paths to the checkout and reload the MCP client
after changing its configuration. An example file is not evidence of the active
client configuration. The launcher forces educator mode, disables general
TypeScript execution and student-write tools, and disables dotenv loading; the
client allowlist narrows the educator server's remaining tools.

For immutable local course-content snapshots and comparisons, use the separate
[course mirror CLI](course-mirror.md). For gradebook refreshes, use the separate
[gradebook workflow](sdm-gradebook-workflow.md).

## Choose the authoring profile

Check the loaded tool list and operator scope before choosing a route. These
opt-in profiles are separate from the connection described above. Merged
source does not establish that a profile is installed or enabled.

- [Prepared draft content](draft-content-foundation.md) creates or updates
  ordinary draft assignments and places supported draft items in an unpublished
  module. It does not publish or set section-specific due dates. Do not replace
  a required section date with a common date.
- [Scoped module authoring](module-authoring-profile.md) can add or edit
  supported unpublished items in either a published or an unpublished module
  without changing the parent's visibility. Its optional container publisher
  has separate operator admission and a required action-time confirmation. It
  refuses draft children and unknown visibility.

## Assignment workflow

### New drafts

1. Read the target course and confirm its exact Canvas ID.
   Reconcile existing assignments first and reuse their IDs; do not create a
   second draft because a prior worker stopped or a response was uncertain.
2. Create the assignment with `published=false`.
3. Use `on_paper` as the temporary submission type.
4. Let the teacher initialize Google Assignments LTI in Canvas before publication. The current MCP tool accepts `external_tool` as a submission type, but it does not configure the complete institution-specific LTI launch.
5. Read the assignment back and verify its ID, title, points, submission type and unpublished state.

### Existing assignments

Before any update, record the assignment ID, name, points, publication state, submission types, dates and a hash of the live HTML description. Build changes from that live version.

For a description-only edit:

1. Reread the live description immediately before writing and compare its hash with the planned source.
2. If another edit occurred, rebuild a nonconflicting change from the fresh
   version. Hold only a substantive conflict and continue independent objects.
3. Call `update_assignment` with `description` only.
4. Read the assignment back.
5. Verify that points, submission types, dates and publication state did not change.

For an unpublished draft, maintained source can complete this sequence in one
`update_assignment` call: supply only `description` and
`expected_description_sha256`, using the literal HTML digest reported by
`get_assignment_details(include_description_sha256=true)`. This opt-in path
checks the exact course/assignment and unpublished state, performs at most one description-only PUT, and independently
GETs the result and protected metadata. Identical content returns
`ALREADY_CURRENT` without a PUT. A changed preimage returns `HELD`; unavailable
write/readback evidence returns `UNKNOWN` or `UNVERIFIED`, never success or an
automatic retry. Reconcile these states with GET before another write. The hash
binds source content; it is not an approval token and has no age limit. Do not
combine this route with `expect_updated_at`, `find`/`replace`, or `require`;
those existing guarded-edit routes remain available separately.

Use the configured API route when the installed connection supports it. If a
capability is absent because of its operator allowlist, report that boundary;
do not route around it. Browser editing is a fallback for an actual API
limitation within the same authorized scope, after reconciling any uncertain
API outcome. It is not a prerequisite or a second draft-creation step. Existing
connections retain their loaded source until deliberately reloaded; a local
test does not establish live runtime adoption. Canvas offers no compare-and-swap
for this edit: a concurrent change between preflight and PUT remains a race, so
coordinate ownership and treat readback differences as a hold.

Canvas `points_possible` is authoritative for the rubric total. Preserve Core and Advanced requirements independently when copying layout or wording between courses.

The scanned Unit 2 test's domain policy and adopted point schedule are retained
in the separate [GrAss Unit 2 contract](https://github.com/sirdanielm/GrAss/blob/main/docs/UNIT2_TEST_GRADING.md).
That academic registration is not a Canvas assignment, rubric, gradebook target
or publication approval. Do not alter live `points_possible`, rubric content,
source-folder organization or gradebook configuration merely to mirror the
allocation. Any such write needs its exact current Canvas target and separate
authorization/readback. Printed forms, keys and private registration evidence
remain outside this public documentation; a retained version does not prove
which form a student received.

## Formative sizing and section due dates

Check the current syllabus and course plan before drafting. Where the chemistry
profile uses a 5–40-point formative scale, 40 is the per-assignment ceiling,
not a target and not a cap for summative assessments. When Advanced has
appreciably more work, typical Core/Advanced splits are 30/40 for larger
assignments and 20/30 for smaller ones. Lighter practice can use lower totals.

Before preview, match each Canvas assignment maximum to the sum of its embedded
rubric. Map any larger worksheet raw scale explicitly to the Canvas scale while
preserving approved criteria and track requirements. This is an authoring rule,
not permission to clamp grades or retroactively edit published work.

Use the due date approved for each section. When the chemistry course plan uses
the first assigned date as the due date, take it from the section's calendar
entry for the initial assignment. A later continuation or review session does
not change that date. Bind real section identifiers, honor the course
time zone, and preserve unrelated availability and publication. If an assigned
date cannot be verified, hold the date for review rather than guessing or giving
all sections the same date.

## Description formatting

Daniel's October 20–21, 2026 assignment-format preference follows 2.4a: do not
repeat the assignment title; use a brief learning intention, concise assigned
scope and directions, clear authoritative worksheet and teaching-slides links,
and a descriptive, item-specific `Criterion | Evidence expected | Points` rubric
with a total. Ground item numbering and approved scoring in the current worksheet
and match the total to live assignment points. Preserve separate Core and
Advanced requirements; never invent worksheet links or point allocations.

Place submission guidance above the embedded rubric. Match the banner to the
assignment's actual submission route. For worksheet pages submitted as images
through a Google Assignments new-window launch, use the
[worksheet image banner](authoring-templates/chemistry/worksheet-images-banner.txt)
as a separate highlighted paragraph before the learning intention. For other
worksheets and simulations launched through an External Tool, use:

> **SUBMIT your work BELOW (scroll down → click "Load [Assignment] in a new window")**

For video activities launched through an External Tool, use:

> **Open the video BELOW (scroll down → click "Load [Assignment] in a new window")**

Keep the closing parenthesis in these External Tool examples. For native file
uploads, text entry or paper hand-in, describe the corresponding submission
action. Match the closing directions to the opening banner. Apply the yellow
highlight and underline styling to the banner.

Before publishing an item or replacing a published link, verify each student
resource under the approved audience and school's sharing policy. Use link-viewer
access with discoverability off only if it is approved for that exact student-facing
worksheet or deck; record any policy restriction rather than widening access. Check the
exact file and keep teacher keys, presenter notes, completed work and folders
within their existing access boundaries. Verify access to the exact file before
handoff. Sharing a resource does not authorize publishing its Canvas draft.

## Embedded rubric policy

- Put one student-visible HTML rubric table in the assignment description.
- Do not create or associate a Canvas-native rubric unless the teacher explicitly requests it.
- When a native rubric must be removed, delete only the association or native rubric requested; never remove the HTML table from the assignment description.
- Match the embedded rubric total to the live assignment's `points_possible` value.
- Preserve rubric criteria and scoring language when making a formatting-only change.

Current visual standard:

| Element | Value |
|---|---|
| Outer border | `2px solid #0b5d3b` |
| Title row | `#0b5d3b` with white text |
| Column header | `#dfeee5` |
| Cell borders | `1px solid #777` |
| Cell padding | `8px` |
| Total row | `#f2f2f2` |

Use the [Chemistry assignment body and rubric template](authoring-templates/chemistry/README.md)
for an editable starting layout. Keep the approved worksheet, criteria, scoring
guidance, and actual Canvas maximum bound to each assignment.

## Module workflow

Canvas can propagate publication when a populated module is published. This was observed during the Unit 2 rollout. A successful API response is not proof that linked assignments kept their intended state.

The sequence below does not expand the
[scoped module publication contract](module-authoring-profile.md#publication-is-a-separate-effect).
That route cannot publish a container holding a draft child. Do not switch
profiles to bypass a hold.

Use this sequence:

1. Create the module with `published=false`.
2. Add each item with an explicit `published=false` unless that exact item is authorized for release.
3. After adding an assignment item, reread both the module item and the linked assignment.
4. Set the intended publication state for each item explicitly.
5. Publish the module container only after every child and linked assignment has been verified.
6. Reread the complete module tree and all linked assignments after the final change.

For the chemistry course structure:

- Put review slides and the track-appropriate study guide at the top.
- Add the test date as a subheader.
- Put the external slide link directly below its assignment. Link a shared deck
  once and give distinct decks their own block labels.
- Use block labels such as `A13/B13 slides`, not `day 13 slides`.
- Preserve assignment order and Core/Advanced differences.

## Verification receipt

For every write batch, keep a privacy-safe receipt with:

- timestamp and target course ID
- object IDs and intended operation
- before and after publication states
- before and after points, submission types and dates when assignments are touched
- description hash before and after description edits
- module item type, position, content ID or external URL
- readback result and any corrective action

Do not store API tokens, student data or full Canvas responses in Git.

## Tool limitations and safe defaults

- `create_assignment` already defaults to `published=false`.
- Maintained source defaults `create_module` to `published=false`.
- Maintained source exposes `published` on `add_module_item`; pass intended
  visibility explicitly and verify the item and linked object. Source defaults
  do not establish the revision loaded by an installed connection.
- The server includes `update_rubric`, but the tracked SDM authoring allowlist does not expose it. If an explicitly authorized native-rubric edit requires it, preserve every criterion/rating ID and the exact association ID, submit the complete replacement set, show the preview, then confirm with its single-use token. Structural additions/removals belong in the Canvas UI. There is no dedicated native-rubric deletion tool. The normal SDM workflow uses description-embedded tables.
- Deleting assignments, modules or module items uses the upstream preview-and-confirm flow. Treat confirmation tokens as single-use and target-specific.

## Final checklist

- Correct course and object IDs
- Correct Core or Advanced scope
- Exact assignment points, rubric total and applicable formative sizing
- Each section's due date matches its approved course plan and calendar
- Expected description links and closing punctuation
- Expected assignment, item and module publication states
- Expected module order and item types
- No native rubric association unless requested
- No unintended submission-type, date or point changes
- Readback completed from Canvas
