# Local Canvas gradebook refresh worker

The worker reads Canvas and updates the bound Google workbook. It imports no
Canvas publisher and has no grade/comment send path. Use this runbook with the
[gradebook workflow](sdm-gradebook-workflow.md) and [goals and status](goals-and-status.md).

**Source and runtime:** this source tree includes protected GET-only refresh,
native EDIT review and Desktop/menu controls, alongside the older full-sync
mode. Routine refresh uses `--get-only`; omitting that flag selects full sync.
Git synchronization does not install, restart or verify the local worker or
FDHS Apps Script menu. Verify the reviewed installation, its mode and fresh
READY before requesting work.

## Architecture and authority

The Chemistry Sheet is the teacher's working gradebook. The separate private
archive records retained submission evidence and its provenance. A
[no-download hold](../OPERATOR-MANUAL.md#download-submission-files) leaves
the gradebook GET route independent. Check each operation's own receipt.

An explicit request fixes both courses, workbook and operation identity. Complete
Canvas capture and fresh native preflight precede one atomic Sheets grade-data
batch. Complete readback and durable coordination cleanup establish completion.

Full sync uses `service.prepare_refresh` and preserves pending score drafts with
their original baselines. It can reconcile GET/EDIT axes; it is not the routine
fallback for helper formulas, custom notes or incompatible proposal layouts.
GET-only mode refreshes protected GET tabs and observation metadata while
preserving every EDIT field and `_Sync!B2`. `_Sync!B5` and `_Sync!B9` describe
the fresh GET; the original baseline in B2 and historical pending count in B10
remain unchanged. Reference tabs and permanent PINs stay unchanged. New GET
coverage does not authorize an EDIT append or Canvas publication.

Ownership requires exact IDs/bindings, not names. Native readback checks selected
values, formats, notes, validations, dimensions, protections, rules and filters,
including unrelated tabs. It does not certify every Sheets feature; owned
generated borders have a shared-edge exception. XLSX checks are narrower.

Canvas uses the existing macOS Keychain connection. Google OAuth uses the
existing approved account with access to the bound workbook. Its Sheets scope
covers that account's spreadsheets; the single-workbook restriction is a local
transport guard. Credentials stay outside Git, cells, Apps Script and logs.
FDHS authorization is required to alter the institutional bound script; workbook
reads do not justify changing login profiles, granting scopes or rewriting script
source. Preserve the existing approved credentials unless setup is authorized.

## Everyday use and local operation

For the reviewed GET-only installation, keep the Mac awake, online and able
to use Keychain.
After separately verified menu deployment, reload the workbook to load it.
Save and pause all worksheet editing, request
**Refresh both courses (Canvas GET only)** once, and use
**Show refresh progress** (dialog: **Canvas gradebook refresh progress**) to
inspect the queued request, receipt and worker heartbeat.
New requests use `REFRESH_GET_BOTH`. Before admission,
require READY no more than 90 seconds old in GET_ONLY mode and a clear queue;
a legacy or full-sync heartbeat cannot admit them. Before resuming edits, require
the exact request VERIFIED,
its complete preservation receipt finalized, and queue cleanup confirmed.
Refresh can take several minutes. The progress dialog is a snapshot; reopen it
to check again. When no request is queued, a displayed result belongs to the
most recent recorded request and its timestamp, not a new refresh.

**Show stored refresh status** (dialog: **Stored mirror refresh status**) is
separate: it reads saved GET snapshot timestamps and course metadata. Use the
progress command for request completion and READY checks. These are maintained
source labels; an older installed menu requires its own adoption check.

**Canvas - Fresh GET** uses the same queue; **Canvas - Review EDIT** only opens
private comparisons. Neither publishes or runs imports/QC. A UUID, updated tab
or READY alone is insufficient. A timed-out watcher may leave work active;
inspect that request instead of queueing another.

The login launch agent polls metadata and reads Canvas for explicit requests.
On the installed Mac, find its working directory and confirm the loaded command
uses `--get-only` before running the CLI from that directory:

```sh
launchctl print "gui/$(id -u)/org.sdm.canvas-gradebook-refresh"
```

Submit one request. Use the UUID returned in either `QUEUED` or
`ALREADY_QUEUED` for each progress check:

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only request
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only status --request-id REQUEST_UUID
```

CLI status reports the local journal state. To verify an existing request's
receipt from the same directory, replace `REQUEST_UUID` below with its UUID.
The Desktop watcher reads the local journal and validates the finalized
receipt, both courses' EDIT preservation and zero Canvas writes.

```sh
.venv/bin/python -B - REQUEST_UUID <<'PYTHON'
import json
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
from sdm_gradebook_desktop import load_json, poll_refresh

config = load_json(Path.home() / ".config/canvas-authoring/gradebook-worker.json")
bindings = load_json(Path("config/sdm-gradebook-workbooks.json"))
result = poll_refresh(Path(config["state_dir"]), bindings, sys.argv[1])
print(json.dumps(result))
PYTHON
```

A controller-enabled gradebook server can request and follow that same operation
with `request_gradebook_get_refresh` and `get_gradebook_get_refresh_status`.
The fixed [three-tool read-only profile](gradebook-read-only-profile.md) omits
those tools. Its operators can use the installed worker or qualified Sheet menu.
If the watcher times out, retain the UUID and resume checking that operation.

### Local diagnostics without network or state changes

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py diagnostics
.venv/bin/python scripts/sdm_gradebook_worker.py diagnostics --request-id REQUEST_UUID
```

Diagnostics reads existing SQLite and bounded private telemetry without network,
credentials or filesystem changes. Read-only/immutable SQLite, active-sidecar
checks and inventory bounds prevent incomplete clean results. Unsafe logs are
ignored.

Output contains aggregate phases/ages, recognized failures and startup pins;
arbitrary exception text is suppressed. `worker_running` remains unverified:
recorded activity is not remote READY. Telemetry uses private bounded rotation
and bounded inspection. Diagnostics never authorizes retries.
No tokens, URLs, bodies, student records or cell addresses enter telemetry.
Startup hashes do not prove later edits are loaded by an old process.

For routine maintenance, first stop new requests, confirm zero unresolved
operations and a clear remote queue, and let active work finish. Resolve holds
before changing code, dependencies, bindings or checkout paths. When quiescent:

```sh
launchctl bootout "gui/$(id -u)/org.sdm.canvas-gradebook-refresh"
# After reviewed maintenance and the correct mode's doctor check:
launchctl bootstrap "gui/$(id -u)" \
  "$HOME/Library/LaunchAgents/org.sdm.canvas-gradebook-refresh.plist"
launchctl print "gui/$(id -u)/org.sdm.canvas-gradebook-refresh"
```

Preserve plist, configuration, checkout and baselines. Never duplicate a loaded
worker; require fresh mode-correct READY after restart.

## Setup and activation

For a new, authorized installation, preserve any existing worker configuration
and state. Never replace an installed worker with a different operation mode or
activate full sync against incompatible/sparse EDIT. From the reviewed checkout:

```sh
uv sync --frozen --group dev --extra local-keychain
.venv/bin/python scripts/sdm_gradebook_worker.py configure
```

`configure` creates, never overwrites, private configuration; it starts nothing.
Default: `~/.config/canvas-authoring/gradebook-worker.json`. Keep the MCP baseline
store; an empty replacement cannot resolve existing references.

For authorized Google setup, enable Sheets API in the approved project, configure
the permitted OAuth audience and retain a Desktop client JSON privately:

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py authorize \
  --client-config /absolute/private/path/desktop-client.json
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only doctor
```

Consent uses PKCE, random state and a short-lived loopback callback; credentials
are created exclusively with mode 0600. `doctor` reads Google and validates local
baselines; it writes neither Sheets nor Canvas and publishes no heartbeat. It
does not prove Canvas authentication, Google write access or successful refresh.
GET-only doctor validates the preservation-compatible workbook; it does not
approve full-sync operation or EDIT coverage changes.

Authorized Apps Script edits require the FDHS account. Verify parent workbook,
back up the entire project, preserve legacy runtime/manifest, compare fresh
source, update once and read back everything. Uncertainty requires readback,
never replay. Reload the workbook; a stale label does not justify replacement.

An authorized foreground GET-only pilot uses `--get-only run`. Generate its
reviewable launch-agent template with:

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only launch-agent \
  --output /absolute/private/path/org.sdm.canvas-gradebook-refresh.plist
```

Generation starts/installs nothing. Review paths and mode before authorized
activation; retain the GET-only flag. Verify complete request/readback
and advancing READY before background use; tests are insufficient.

### Pinned macOS role templates

An installer can bind a GET worker or private archive launcher to a reviewed
Python installation. Use a dedicated, quiescent release directory. Keep
credentials, captures, workbooks and writable state outside its code trees.
The installer's trusted review covers the Python build, frozen dependencies,
startup hooks, role scripts and their import locations. For the private
archive, confirm where its workflow actually imports its domain package and
provenance helper, including in child processes. Stage the domain package
alone in its import root and the provenance helper alone in its own directory.
A legacy adapter with fixed paths into shared checkouts needs a separately
qualified installation that resolves its imports to the isolated directories.

From the reviewed source, run the bootstrap under the macOS system Python.
Here `SOURCE`, `PIN` and `MANIFEST` are absolute paths. `PIN_SHA` is the
reviewed SHA-256 of the private role pin. Provisioning inventories the staged
installation and writes a new private candidate manifest.

```sh
/usr/bin/python3 -ISB "$SOURCE/scripts/sdm_macos_role_runtime.py" provision \
  --source "$SOURCE" --role get --pin "$PIN" --expected-pin-sha256 "$PIN_SHA" \
  --release-manifest "$MANIFEST"
```

For the archive, use `--role archive` and supply `--archive-domain-root`,
`--archive-provenance-helper` and `--expected-archive-composition-sha256`.
The last value pins the reviewed `runtime-imports.json` beside the private
`refresh_workflow.py`. Its fields are `schema` (1), `domain_root`,
`provenance_helper` and `entrypoint_sha256`. The paths must identify the code
used by that workflow. Compare
the candidate manifest with the intended release, exercise the role in its
development installation, and retain the approved manifest and bootstrap
digests in a separately controlled launcher outside the measured code trees.
Embedding the new digest in a measured wrapper would change the release.
Recomputing the expected digests from live files at startup would defeat the check.

Run the same bootstrap with `verify` in place of `provision` and add
`--expected-release-sha256 "$RELEASE_SHA"`. To generate the GET-only
LaunchAgent after its usual doctor check, provide the same reviewed pins.

```sh
"$SOURCE/.venv/bin/python" -B "$SOURCE/scripts/sdm_gradebook_worker.py" \
  --config "$CONFIG" --get-only launch-agent --output "$OUTPUT_PLIST" \
  --runtime-pin "$PIN" --runtime-pin-sha256 "$PIN_SHA" \
  --runtime-release-manifest "$MANIFEST" --runtime-release-sha256 "$RELEASE_SHA" \
  --runtime-bootstrap-sha256 "$BOOTSTRAP_SHA"
```

An archive installer can generate its matching argument vector with the
following command. Store the reviewed vector in the private wrapper or
scheduler. It checks the bootstrap before running it, then verifies the role
installation before dispatch. The example asks the archive workflow for help.

```sh
/usr/bin/python3 -ISB "$SOURCE/scripts/sdm_macos_role_launcher.py" \
  --source "$SOURCE" --role archive --pin "$PIN" --expected-pin-sha256 "$PIN_SHA" \
  --release-manifest "$MANIFEST" --expected-release-sha256 "$RELEASE_SHA" \
  --expected-bootstrap-sha256 "$BOOTSTRAP_SHA" -- --help
```

Keep the previous release and its launcher together for rollback. A passing
startup check establishes the files present at admission. Use the worker
heartbeat and operation journal, or the archive's verified capture receipt,
to establish service health.

## Coordination and crash recovery

Request/claim/applied/status/heartbeat metadata contains no student records or
credentials. Editors can see it; it is coordination, not authority. Document and
file locks prevent duplicate admission; ownership/nonce checks detect competing
workers.

SQLite FULL commits and immutable private manifests precede dispatch:

`CLAIMING → CLAIMED → PREPARED → SENDING → VERIFYING → VERIFIED`

A failure before send becomes HELD; any possible send without verified readback
becomes UNCERTAIN. Preserve the original mode, identity, preimage and manifest.
Absent markers, empty SQL fields or currently missing grades/comments do not
establish that an old write never occurred.

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only reconcile REQUEST_UUID
```

Reconciliation reads the original operation and native result; it never resends
grade data. It accepts SENDING, VERIFYING, UNCERTAIN and VERIFIED, not HELD.
Retain `--get-only` for a GET-only operation; use the original full-sync mode
only for an operation recorded in that mode. Recovery validates the persisted
mode, rather than treating absent legacy fields as a GET-only receipt. Require
verified receipt plus finalized cleanup; never change modes to force recovery.

For `readback_differs`, retain the original UUID, batch, applied marker and
workbook preimage. Inspect the request with read-only diagnostics and compare a
fresh read of the bound workbook with the saved plan. Once the comparison is
qualified on the installed revision, reconcile the original request. Its
Canvas fetch timestamp remains the timestamp of the original GET.

When Sheets adds GET columns, it can copy formatting into blank cells below
the managed grade rows. For a band longer than two rows, readback checks every
new column against the saved right edge, row by row. This includes growth by
exactly two columns. Short formatting tails keep their existing checks.
Unexpected cells and changes to grades, teacher fields or protections still
hold the request.

If an applied GET still matches both Canvas snapshots and the original EDIT
and sync fields, the worker can inspect drift confined to `Grader Proposals`.
It compares the workbook with the saved plan. Merged ranges on every sheet and
workbook named ranges must match the preimage. Review the reported proposal-tab
changes, including the changed cell count and affected fields, before using the
digest to authorize cleanup.

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only reconcile-proposal-drift REQUEST_UUID
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only reconcile-proposal-drift REQUEST_UUID --confirm-digest REVIEW_DIGEST
```

The confirmation rechecks the saved batch, applied marker and exact workbook
digest. Cleanup writes only queue metadata and leaves the proposal edits in
place. The journal records `RECONCILED_APPLIED` after metadata readback. The
Sheet menu shows `HELD` for that old request until the next refresh. The
procedure preserves the original Canvas fetch time. Wait for READY, then
request one fresh GET and require a finalized `VERIFIED` receipt.

Only after inspecting and repairing an explicitly **pre-SENDING** hold may an
authorized operator retire its exact queue records:

```sh
.venv/bin/python scripts/sdm_gradebook_worker.py --get-only release-held REQUEST_UUID --confirm
```

Use the operation's original mode flag. Release changes no grades and
preserves private evidence; it refuses SENDING, VERIFYING and UNCERTAIN. Cleanup
has its own intent/readback. Never delete journals, clear arbitrary metadata,
replace UUIDs, renew an uncertain operation or resend its saved batch.

## Limits and tradeoffs

| Control | Source behavior |
| --- | --- |
| Idle poll | 30 seconds by default; failure backoff capped at 300 seconds. Lock contention waits without claiming READY. |
| GET-only admission | READY no more than 90 seconds old, explicit GET_ONLY mode, and clear queue. |
| Canvas read | 100 published graded assignments; 120 seconds/course. Incomplete captures retain the previous mirror. |
| Google read | Worker factory: 100,000 allocated cells/chunk and five-second pacing. Whole-capture limits still apply. |
| Whole capture | 80 MB cumulative, 200 chunks, 180 seconds; bounded quota cooldown for workbook reads. |
| Request/plan lifetime | Ten/five minutes; expiry holds before dispatch. |
| Sheets grade-data send | One batch, no transport retry; durable mode and sole-send evidence precede dispatch. |

The [timing table](sdm-gradebook-workflow.md#timing-and-freshness) separates
worker freshness from publisher approval and client timeouts.

Larger bounded read chunks reduce request overhead while increasing per-response
memory; pacing trades latency for quota headroom. These are source settings,
not proof of a running process's loaded configuration.

Allocation bounds are not student counts. Capture is an interval, not an atomic
snapshot. Both modes require independent fresh preflight and full selected-field
readback. Sheets has no compare-and-swap; coordinate editors because locks cannot
prevent edits or restore an overwritten intervening change.

## Validation and references

Test fictional transports and run repository Python, lint/types and menu checks.
Never test a live student write. Tests, hashes and merges do not prove activation
or READY; retain real evidence privately.

The detailed September activation, historical runtime counts and validation
logs remain in the
[immutable baseline runbook](https://github.com/sirdanielm/canvas-mcp/blob/d0794b247df2b865150c4805d816b9075768ae92/docs/sdm-gradebook-worker.md).
They are historical evidence, not permission to resume a paused worker or replay
an old request. Current completion and holds belong in
[goals and status](goals-and-status.md).

Primary references: [desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[batch atomicity](https://developers.google.com/workspace/sheets/api/guides/batch),
[developer metadata](https://developers.google.com/workspace/sheets/api/guides/metadata)
and [Sheets limits](https://developers.google.com/workspace/sheets/api/limits).
