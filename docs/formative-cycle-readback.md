# Read back the Canvas leg of 12HRsdmGrAss

**Development adapter, not installed scheduling.** The [existing collector](../OPERATOR-MANUAL.md#download-submission-files)
still owns the only Canvas GET and delta downloads. Observe an already accepted
capture, with all live clients off:

```sh
.venv/bin/python -m canvas_mcp.gradebook.formative_cycle_readback \
  --claim "$PRIVATE_CLAIM" --claim-sha256 "$PINNED_CLAIM_SHA256" \
  --cycle-id "$EASTERN_DATE_AND_SLOT" --semester "$EXPECTED_SEMESTER"
```

This reads private files on the collector Mac. It never fetches, extracts,
uploads, stages, authenticates a caller, writes grades or starts a retry.
Keep the inputs and aggregate output private. The command is not itself a
trigger, a signer, an Apps Script transport, or a substitute for an installed
collector. No changes to the installed profile or enabled tools are needed
to test the adapter offline.

## Bind once; reopen, don't redispatch

A trusted owner supplies the **independently retained** SHA-256 of the exact
claim bytes. Don't compute expectations from a pending handoff, infer a
semester from a file date, or use location/JSON status as authentication.
The owner needs to retain the request before dispatch and seal it with the
accepted collector pins afterward. Without that process, leave the handoff
unqualified. It is not installed by this change.

| Private claim fields | Binding |
|---|---|
| `schema`, `cycle_id`, `attempt` | `CANVAS_FORMATIVE_WINDOW_V1`, `YYYY-MM-DD-AM` or `YYYY-MM-DD-PM`, positive integer |
| `semester`, `opens_at`, `closes_at`, `requested_at` | Authorized term key, open-inclusive and close-exclusive dates, actual request time; all dates with UTC offset |
| `origin`, `courses` | Exact HTTPS Canvas origin; exactly `core` and `advanced`, each with independently selected `course_id`, `term_id`, `gradebook_sha256` and `versions_sha256` |
| `local_gradebooks`, `zip_root`, `delta_root` | Registered absolute canonical parent of the archive and local library, approved legacy ZIP root and prior delta root |
| `capture_id`, `pointer_sha256`, `intake_sha256` | Native UTC capture ID, exact accepted LATEST.txt bytes including newline, exact canvas-library/index/intake/&lt;capture_id&gt;.json bytes |

The last two per-course pins are for `gradebook-verified.private.json` and
`normalized-versions.private.json` in the same capture. The collector's
`CANVAS_SUBMISSION_LIBRARY_INTAKE_V1` doesn't independently pin those two.
A trusted LocalGrAss operator intake receipt's `source` table for this same
capture can supply those hashes. Keep its operator, worklist and intake pins
separate; a verified archive isn't an approved worklist.

The Eastern slots are 03:00–14:59 and 15:00–02:59 (local calendar time).
An earlier accepted capture cannot stand in for this slot's GET. An older
original **can** be reused if the fresh normalized inventory and index agree
on assignment, user, attempt, source version, attachment ID, metadata signature
and size and the file still hashes correctly. Reopening a receipt later does
not change its cycle, authorize a stale claim or bypass a closed term.

For each current submission, the saved GET must agree with the normalized
submission ID, attempt, type, timestamp and exact attachments. Matching file
ID and length alone cannot qualify a replacement. The normalized filename
hash and one complete metadata observation must also match. The archive
comparison accepts equivalent time offsets and rotated signed URLs. The
separate gradebook comparison still requires the exact pinned snapshot.

Each file or ZIP member must match its indexed SHA-256. Any MD5, SHA-1 or
SHA-256 supplied by Canvas must also agree with those bytes. The reader
checks all supplied digests in the same pass. A legacy checksum can reject
a file but can never replace the required SHA-256. A conflict holds that
course's archive while preserving its verified gradebook and the other
course's results.

## Read the result

- `receipts` contains per-course `12HRsdmGrAss.v1` envelopes. A verified
  GRADEBOOK counts exact saved assignment endpoints against the mirrored
  catalog, including non-formative assignments. It independently rebuilds
  the published graded snapshot from roster, sections and raw GETs and
  compares the saved gradebook and summary. It doesn't refresh a Google Sheet
  or certify a review decision.
- ARCHIVE points to its gradebook receipt. It counts locally hash-verified
  original versions against indexed versions **for that course**, not students
  or new downloads. A file referenced in both courses counts once per course.
  `private_canvas_archive` splits new, reused, unverified and history gaps.
  ZIP members are streamed by exact unique name; no extraction. Non-provider
  history gaps hold this stage. Provider notes do not prove Google originals
  or actual submission. Native ChatGPT Library is always `UNVERIFIED`.
- Exit 0 means both captures' stages verified. Exit 2 means at least one
  hold. Preserve independent successful receipts. A held 0/0 with null detail
  means unknown coverage, never a successful empty result. A shared trust or
  pointer failure returns no envelopes. A partial or rejected capture must
  not fall back to yesterday's pointer.
- Replays retain the same receipt IDs for the same pins; verification times
  may advance. Use the first accepted verification time in Runs. Reconcile
  uncertain results using the original claim, never another download. Failure
  to verify is not evidence of a blank, missing work or a zero. Apply the
  approved semester, assignment and provider eligibility checks downstream.

Files must be owner-private, regular and free of symlinks. Metadata reads
are bounded at 128 MiB per file, payloads at 512 MiB and ZIPs at 128 per
course. Out-of-bounds sources hold. Confirm permissions, these limits and
elapsed local hash time against actual collector evidence before cutover.
To exercise the CLI, replay, component holds and time boundaries without any
operator credentials, use `.venv/bin/python -m pytest -q tests/test_formative_cycle_readback.py`.

## Rehearse the two-course handoff

Run `.venv/bin/python tests/test_formative_cycle_readback.py` from the repo
root with the development package and pytest available. It emits four
fictional aggregate receipts to stdout. No collector or credentials are used.
Choose one case per invocation.

| Option | Expected result |
|---|---|
| `--case complete` (default) | Both gradebooks and both archives verify. |
| `--case core-replaced` | A replacement with unchanged file ID and size holds only the Core archive. |
| `--case advanced-missing` | An unavailable ZIP holds only the Advanced archive. |

Paths and student-shaped fixture rows stay in an ephemeral directory. Feed
the same output to the controller twice to exercise lost acknowledgement
and deduplication. Running the generator again creates a new temporary
owner and therefore different receipt IDs. Read each envelope's status.
The fixture generator exits successfully even when it simulates a hold.
