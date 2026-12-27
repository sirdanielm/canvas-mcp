# Local gradebook connection release gate

The SDM installer CLI (`scripts/install_gradebook_connection.py`) checks
`--release-evidence` before writing a connection or backup. This applies to
initial installation, `--upgrade`, `--add-get-controls` and `--add-batch-controls`.
The release record grants no classroom or publication authority.

## Qualification in an isolated checkout

1. Commit the intended source in a clean checkout without a live `.env`.
   Obtain an independent Codex review of that exact revision and keep the
   review reference privately.
   Resolve findings and repeat review if the revision changes. The operator
   prepares a small JSON review record outside the checkout. Replace the
   placeholders with the actual revision and reference.

   ```json
   {
     "kind": "independent_codex",
     "source_revision": "exact 40-character Git commit SHA",
     "reference": "Actual private independent review record reference",
     "disposition": "PASS"
   }
   ```

2. Use the candidate's isolated, dependency-ready POSIX environment. Keep
   review and output files in a private directory outside Git. Use a new
   output filename for each qualification. Run

   ```sh
   .venv/bin/python scripts/release_gate.py --review /private/path/review.json \
       --output /private/path/release-evidence.json
   ```

   The checker directly runs a fixed set of existing mock-transport and
   state-machine regressions plus the installer-gate regression, in an isolated
   test home, with fictional credentials and the candidate's own Python source.
   Version 2 embeds the JUnit suite without the host name in an owner-only
   JSON receipt. Both qualification and installation verify the report digest
   and match every test and parameter ID exactly once. Missing, duplicate,
   unrelated, failed or skipped cases block installation. Keep the actual
   review and private test output. The review reference records the operator's
   attestation and does not authenticate a reviewer. Requalify after any
   revision change, including a merge. Older records remain historical.

3. For separately authorized installation at an idle checkpoint, use the
   clean checkout named by `config/sdm-gradebook.toml.example` at the tested
   revision. The installer checks its working directory, launcher and virtual
   environment command. A review clone cannot install a different checkout.
   Git index flags that hide tracked changes block qualification and installation.
   Preserve any dirty operational overlay and defer adoption to its owner.
   Follow [local setup](sdm-gradebook-workflow.md#local-setup) and preserve
   publication flags, existing journals and rollback files.

4. Record an installed revision only after configuration and loaded process
   agree. Native acceptance and readback require their own verification. No
   live grade or comment write is required to qualify software offline.

## Private diagnostics and recovery

The release owner keeps the JSON evidence and stderr events privately.
`canvas.local-release-event.v1` maps the [shared logging contract](https://github.com/sirdanielm/GrAss/blob/9a9ce7250a989de4f0d17ac002804936598f0cdd/docs/PIPELINE-LOGGING-CONTRACT.md)
to these single-stage commands. Each invocation is one execution, sequence
and run with one attempt, so their observed start and elapsed times coincide.
Start and terminal events share a run ID. The revision checkpoint links a
verified test count or configuration update count to the source. Receipt
observation and file readback have separate states. An unchanged configuration
is skipped. No queue or paid path exists here, so waiting time and billing
are null. New model calls, tokens and estimated model cost are zero for these
commands only. Infrastructure costs are unobserved.

Initial installation can add the first MCP server to an existing configuration.
A different launcher or custom connection is held before any backup or change.
Once a backup or configuration write can begin, an unverified result is unknown.
A missing terminal event or unknown result requires reconciliation against the
existing evidence, backup and configuration before a fresh invocation. There
is no automatic restart. A new run gets a distinct ID. The installer checks
for existing settings and leaves matching entries alone. The release owner
checks this mapping at each release with `tests/test_release_gate.py`, including
interruption, private diagnostics and an unchanged second invocation.

## Timing and recovery invariants

- Approval expiry (actual authorization) is independent of the operation timer,
  transport deadline and the overall job budget. A client timeout never extends
  an authorization. Keep the existing source-owned timings in
  [Gradebook workflow](sdm-gradebook-workflow.md#timing-and-freshness).
  Verify the timeout values on the installation host.
- The admission-lock tests exercise a busy-then-free handoff before any network
  call, without weakening the fresh worker heartbeat requirement. A still-running
  original operation remains pending. Do not launch or send another.
- The quota/capture deadline and preflight tests distinguish bounded safe reads
  from possible writes. The worker interruption/reopen and readback tests
  verify durable intent, retained UNKNOWN and no second write after a possibly
  committed request. Do not blindly retry an unresolved outcome.
- The chunk tests demonstrate a 159-proposal fictional class-sized batch with
  158 unique eligible writes and one never-lower hold, plus genuine grant
  expiration/revocation. A chunk limit is not the overall class limit. Existing
  partial-evidence holds and never-lower/approval policies remain unchanged.
- Google login/callback tests use only fictional callback data; no real keychain,
  identity or account access is part of qualification.

Only the local gradebook installer CLI enforces this release record.
The template targets the macOS deployment. Windows test fixtures do not
qualify that deployment. Internal Python helpers remain for isolated tests.
Other launchers, package builds, private adapters and manual checkout changes
require separate controls. GitHub Actions and branch protection remain in
effect independently.
