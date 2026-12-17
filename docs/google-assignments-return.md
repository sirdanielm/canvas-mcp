# Return a Google-owned assignment score to Canvas

CanvasMCP owns routing, the private approval and closeout records, and Canvas
readback. The school instructor's browser is the sender for **Google-owned**
assignments: use Google Assignments' **Return**. Use the ordinary Canvas writer
or SpeedGrader procedure if the exact placement is **Canvas SpeedGrader**.
Both can appear as `external_tool`, launch Google Assignments, or collect a
Google Doc. The Canvas type, filename, document format and LTI brand do not
tell you who owns grading. Do not switch an assignment's setting to post.

## One approved score, from review to verified delivery

1. **Read the saved grading owner.** In the school instructor account, verify
   the saved grading choice for the exact course, assignment and current
   external placement. Exit the settings without saving changes. If it is
   Google-owned, open its teacher-view turn-ins. A Canvas download can be used
   as evidence when its identity, version and current attempt match. A copied
   template, Drive-folder membership or an opened file is not a turn-in.
2. **Bind and preview.** Match the instructor's Google turn-in to the exact
   Canvas learner, placement and current submission attempt. Check material
   versions and the teacher-set denominator, and independently reread the
   exact current score and comments in each system. Hold a guessed match,
   wrong attempt, material change, unexpected pre-existing score, or feedback
   that might be released along with the score. Keep holds local to the
   affected learner. If both views already agree on the returned, posted
   score for the same attempt, close it as already current, without sending.
3. **Get exact score-only approval and record intent.** Reuse valid approval
   for that learner, assignment, attempt, score and Google Return channel;
   never infer it from a sweep result or a matching status. Check the
   retained case journal before editing any provider draft. Keep one private
   journal per Canvas course + assignment + learner + attempt across turns
   and across browser/operator sessions. With exclusive ownership of the
   case, durably record the exact preimage, material version, approval and
   one send intent **before** changing anything. Never create a new journal
   to evade an old intent.
4. **Return only that score.** In the matched school instructor tab, confirm
   the exact score against the unchanged denominator and Return the single
   selected turn-in. Do not add or alter comments, rubric or overall feedback,
   lateness, exemptions, posting policy, assignment settings, or membership.
   Google Return can notify the student and restore edit access. Do not use
   a Canvas API/CSV push as a fix for Google-owned Return or invent a separate
   Classroom API route for Canvas LTI turn-ins. Batch Return is not qualified
   here. Use a single exact learner even if the browser offers Select All.
   Record the actual acknowledgement privately. A vanished dialog, timeout
   or interruption is **unknown**, not permission to try again.
5. **Independently reopen Canvas.** Reread the exact Canvas submission using
   the known course, assignment and learner, including prior comments and
   private grade fields. Verify current attempt, official and entered score,
   posted status, and unchanged comments and protected status. A provider
   acknowledgement does not establish Canvas delivery; a close-looking
   Canvas score does not identify who sent it. Update the linked proposal's
   publication status only after the exact result is verified (or explicitly
   mark it already current). If sync is delayed, only reread; never Return
   again solely because the grade has not appeared.

Google's [grade and Return procedure](https://support.google.com/edu/assignments/answer/9118349?hl=en)
describes the instructor controls and student-facing effects. The score-only
route does not provide authorization to send feedback.

## Offline check of owner-only evidence

From this checkout, use an existing test/operational Python environment:

```sh
PYTHONPATH=src python -m canvas_mcp.gradebook.google_assignments_return "$PRIVATE_RETURN_PACKET"
```

The evidence-file reader requires operating-system support for no-follow,
nonblocking open and ownership checks. Unsupported platforms fail closed
with `INVALID_INPUT_NO_ACTION`.

This emits only three fixed-code fields: `disposition`, `provider`, and
`canvas`. It does not collect or authenticate private evidence, lock the
case, create approval, operate the browser, send, or update a workbook. The
operator must preserve original records privately, independently establish
their provenance/freshness and assemble the single-target input below. Do not
commit packets, launch URLs, student identifiers, comments, or journal files.
Use a mode-0700 private directory and a mode-0600 regular input file.

| Field | Private input (object unless noted) |
| --- | --- |
| `contract`, `canvas_origin` | `GOOGLE_ASSIGNMENTS_RETURN_V1`; the registered Canvas HTTPS origin. |
| `requested_action` | Only `GOOGLE_ASSIGNMENTS_RETURN_SCORE_ONLY` is supported. Omitting this top-level field preserves the V1 score-only default. An explicit null or any other value blocks score routing. |
| `target` | `course_id`, `assignment_id`, `user_id`, `submission_id`, `attempt` (positive integers or canonical numeric strings); exact Canvas `submitted_at`; approved/proposed `score` and `points_possible` (numbers or decimal strings). For Google-owned work, include the SHA-256 `material_version_ref` from the reviewed material manifest. |
| `owner_observation` | Exact `course_id`, `assignment_id`, `points_possible`, `observed_at`; `source: SAVED_INSTRUCTOR_LTI_SETTINGS`; `grading_owner: GOOGLE_ASSIGNMENTS` or `CANVAS_SPEEDGRADER`; exact saved Google `placement_url`; and `placement_ref`, SHA-256 of that URL's UTF-8 bytes. Do not infer the owner from the URL. |
| `google_before` (preview only) | Exact five scope fields mapped from instructor evidence, `placement_ref`, SHA-256 `material_version_ref` of the independently verified material manifest, `canvas_submitted_at`, `provider_turned_in_at`, `observed_at`, `points_possible`, `state` (`TURNED_IN` or `RETURNED`), `feedback_status: NONE` if verified, and `score` (null when absent). |
| `canvas_before`, `canvas_after` (latter only on readback) | Exact `request_url` without query (`<origin>/api/v1/courses/<course_id>/assignments/<assignment_id>/submissions/<user_id>`), `observed_at`, and unchanged native `submission` response with complete `submission_comments`. Canvas can represent an unexcused submission with native `null` or `false`; an absent field or an excused submission is held. Capture request options separately if needed for audit. |
| `journal` | `phase: NO_PRIOR_INTENT` only when existing owner history has been checked and is clear. Otherwise preserve `INTENT_RECORDED`, `SEND_UNKNOWN`, or `RETURN_ACKNOWLEDGED`; include the original five scope fields, canonical `canvas_origin` without a trailing slash, `canvas_submitted_at`, `placement_ref`, `material_version_ref`, `score`, `points_possible`, `channel: GOOGLE_ASSIGNMENTS_RETURN_SCORE_ONLY`, `intent_at`, and `intent_ref` and `approval_ref` (SHA-256 of the original private receipts). `RETURN_ACKNOWLEDGED` additionally requires `acknowledged_at` and SHA-256 `acknowledgement_ref` of the actual acknowledgement. |

Use observed ISO 8601 timestamps with a timezone. Do not substitute file
modification times or new approval references for missing original evidence.
If approval or acknowledgement is missing, recover the genuine original
receipt; do not synthesize one. A no-prior-intent phase paired with an intent
or acknowledgement reference or timestamp goes to reconciliation. If an older
packet lacks an original binding, recover it from the retained evidence before
claiming verified delivery.

- **`HOLD_UNSUPPORTED_RELEASE_ACTION`** stops an explicit feedback, combined or
  unknown request before either score route. Prior intent or conflicting
  history takes precedence and requires `RECONCILE_NO_REPLAY`. Both outcomes
  exit 1. Keep feedback drafts intact. Separately confirm the exact feedback,
  recipient, turn-in and any grade or notification that Return could release.
  The score checker cannot authorize or verify that release. Never use a
  Canvas comment or a second Return to resolve an uncertain provider action.
- **`PREVIEW_ONLY`** is not approval. **`USE_STANDARD_SPEEDGRADER_REVIEW`**
  exits this lane, not its normal approval or targeting process.
- **`ALREADY_CURRENT_NO_SEND`** closes an already-returned, independently
  posted score with no new action. Both Canvas posting and grading timestamps
  must fall between the current attempt's submission and the Canvas observation.
- **`VERIFIED_POSTED`** requires recorded Google acknowledgement and exact
  current Canvas readback. It describes what both systems evidenced.
- **`RECONCILE_NO_REPLAY`** preserves the intent even when Canvas has the exact
  score but provider acknowledgement is unavailable, or the provider has
  acknowledged but Canvas is pending or mismatched. Holds and invalid inputs
  never authorize another send.

Exit 0 marks a preview, SpeedGrader handoff, already-current or verified
result. Exit 1 is hold/reconcile. Exit 2 means the private packet cannot be
validated. The source change adds no MCP write tool or scheduled dispatch.
The retained pair of prior individual Returns is operational evidence for
that placement only, not approval for a new placement or batch.
