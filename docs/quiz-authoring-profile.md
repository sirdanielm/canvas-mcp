# Unpublished quiz banks over local MCP

This educator profile uses the existing Python Canvas connection. It creates
one mixed Classic course question bank per unit and a New Quiz with two
separate New Quizzes item banks. It works through the Canvas API on local
stdio. It has no browser driver, database, publish command, general course
writer, enrollment access, submission workflow or grade delivery tool.

## What the teacher gets

- The common bank contains the unit's multiple-choice, written and calculated
  records. Its question titles preserve the learning target and source ID.
- Two linked pools contain the selected 60 multiple-choice and 12 formula
  questions. The quiz draws 13 and 2 respectively at two points each. The
  teacher can reuse content across assessments. The pools are snapshots from
  the same source. Editing one in Canvas does not synchronize its other copies.
- The quiz and backing assignment must both be unpublished and undated.
  The assignment has SIS passback disabled. The workflow uses no module
  placement. Canvas banks are teacher resources and have no quiz publish toggle.
- This profile expects a private, unpublished teaching course with New Quizzes,
  Canvas cartridge import, and the relevant authoring permissions enabled.
  It requires teacher authorization for the target, content and action.
  A preview digest binds the request. It cannot convey authorization.

[New Quiz Items](https://developerdocs.instructure.com/services/canvas/resources/new_quiz_items)
exposes bank references for reading. To create references, this server builds
a narrow Canvas cartridge with QTI bank and selection resources and uses
[selective content migration](https://developerdocs.instructure.com/services/canvas/resources/content_migrations).
Canvas must recognize each expected resource and its identifier. The format
marker identifies the Canvas variant. There is no course settings document.
Only exact bank and quiz IDs are selected, including when Canvas also lists
the quiz's backing assignment. A list of sample questions cannot satisfy a
linked draw check.

## Start a separate connection

Use the [existing local setup](sdm-canvas-authoring-workflow.md#local-setup-and-connection-checks)
and its OS keychain. In a dedicated checkout, install the frozen environment
with `uv sync --frozen --no-dev --extra local-keychain`. The launcher checks
the configured origin against the local installation's approved Canvas origin.
The stdio process runs from that checkout. Use a separate connection name
such as `quiz-authoring`. Installations with managed Canvas connections may
reserve the `canvas-` prefix for their existing profiles.

```sh
.venv/bin/python -I scripts/quiz_authoring.py --profile "$PRIVATE_PROFILE"
```

Keep the profile and its source outside Git, with a private directory (0700)
and owner-readable files (0600). Supply the absolute path in the launcher.
A profile has the following fields.

| Field | Scope |
| --- | --- |
| `schema`, `origin` | Integer 1 and the exact Canvas connection origin |
| `course`, `code`, `term` | Numeric course ID, exact current course code and numeric enrollment term ID |
| `actor` | The shared course-history actor digest of the origin, slash and current numeric Canvas user ID |
| `source`, `source_sha256` | Canonical absolute local path to the reviewed UTF-8 JSON and its exact SHA-256 |
| `units` | Array of distinct positive unit numbers |

The current input schema is `chemistry.common-bank.v2` with status
`LOCAL_DRAFT` and a `units` array. The synthetic fixture in
`tests/test_quiz_authoring.py` illustrates the complete data shape. Each
unit contains `unit`, `items`, `banks`, `pool` and `quiz`. References use
stable unit-prefixed item IDs. A formula record carries a formula, variable
bounds, precision, absolute tolerance, instructions and twelve keyed value
sets. Review source alignment and calculations before pinning the file.
The caller cannot supply arbitrary HTML, package paths, URLs or import options.

Both readers are available by default. Set `ALLOWED_WRITE_TOOLS` on this
connection to exactly one of `create_unpublished_quiz_set` or
`create_quiz_verification_export` for an authorized write. Missing, wildcard
and mixed policies expose neither writer. The separate export connection can
never import a quiz. The general server's catalog stays unchanged.

## Create and verify

1. Call `inspect_quiz_drafts(course_id, unit, part)` for `common`, then carry
   that part through verification before continuing with `review`. Check
   inventory and source counts. Existing matching content and concurrent
   migrations block creation. Resolve discrepancies on the source course.
2. For a `PREVIEW` with step `STAGE`, pass the same arguments and
   `preview_sha256` to `create_unpublished_quiz_set`. The server saves one
   intent, creates a selective migration, and uploads the deterministic file.
3. Inspect again. Once Canvas offers exactly the selected content, review the
   `IMPORT` preview and use its new digest for one submission. Course changes
   or a mismatched digest stop that submission before dispatch.
4. On `PENDING`, inspect again with bounded backoff. A New Quiz can exist
   briefly without bank links after conversion. An empty quiz is pending
   for at most five minutes from import intent and then held. Never resend
   on a timeout, unknown result or delayed read. Reconcile using the receipt,
   the migration ID, exact target inventory and Canvas status.
5. A `VERIFIED` common bank has been read page by page and checked against
   the reviewed source. A verified quiz requires one linked assignment, two
   distinct active banks, exact bank sizes and sample counts, 30 points,
   shuffling, a scientific calculator, unlimited attempts with highest score,
   and an unpublished assignment before and after reading the quiz. The live
   [New Quiz result settings](https://developerdocs.instructure.com/services/canvas/resources/new_quizzes#resultviewsettings)
   must explicitly restrict results and disable display of correct answers.
   Missing or inconsistent flags hold the check even if an earlier export
   passed. No student attempt or grade is created.

Repeated reads compare against the original verified receipt. For an older
receipt without answer-visibility evidence, all original fields must still
match. A successful live check then saves `verified-live.json` alongside
`verified.json` with the two flags and a digest of the original record.
Later checks compare both records. The original remains unchanged.

A file-only preview can occur if an older compiler omitted the format marker.
For this exact case a corrected compiler may offer a single
`REPLACE_FILE_ONLY_STAGE` preview. It checks the old digest, matching
attachment, untouched course and lack of import intent. It uses the same
waiting migration, retains both packages and requires a new import preview.
There is no automatic retry of a dispatched write or destructive rollback.

## Independent check and receipts

Call `inspect_quiz_export(course_id)` to check every verified quiz in the
profile and preview its assignment IDs. Under the export-only policy,
`create_quiz_verification_export(course_id, preview_sha256)` requests one
[selective Common Cartridge](https://developerdocs.instructure.com/services/canvas/resources/content_exports)
with notifications disabled. A later inspection retrieves that accepted
archive through the existing private downloader. `DOWNLOADED` includes the
saved QTI comparison. The check matches the exported bank IDs to the quiz's
references, compares each item, key and numeric value set, and simulates
1,000 draws per unit locally. It records the original export's SHA-256.
A repeat inspection reuses those bytes and checks the live links again.
It does not create a new snapshot of subsequent edits to bank contents.

Some Canvas exports report zero total points in both summary fields even when
the live quiz, backing assignment and saved groups all agree on 30. The result
then includes `EXPORT_TOTAL_DIFFERS_FROM_LIVE`. Keep the original export as
evidence, check the current points in Canvas and avoid reimporting that file.

The shared course-history journal stores `quiz-state` next to the private
profile. A file lock serializes work. Immutable per-phase intents and receipts
are separate from aggregate events. The shared event schema records run,
sequence, stage, attempt and checkpoint IDs, UTC boundaries, elapsed time,
coverage, disposition and readback. Local code makes zero model calls.
Unobserved billing and provider labels are null. Keep the entire private
directory for recovery. Credentials, signed URLs, question bodies and student
records do not belong in logs or Git.
