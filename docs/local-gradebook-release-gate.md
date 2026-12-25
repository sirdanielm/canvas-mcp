# Local gradebook connection release gate

The existing SDM installer (`scripts/install_gradebook_connection.py`) now
requires a private exact-revision qualification record for installation,
`--upgrade`, `--add-get-controls` and `--add-batch-controls`. No configuration
file or backup is written until it validates the record. This is a release
gate, not a student-work, teacher-approval, or publication gate.

## Qualification in an isolated checkout

1. Make the candidate clean and commit the exact intended source; independently
   review that revision using Codex. Preserve the review reference privately.
   Resolve findings and repeat review if the revision changes. The operator
   prepares a small JSON review record outside the checkout, with this shape
   (placeholders are not evidence):

   ```json
   {
     "kind": "independent_codex",
     "source_revision": "exact 40-character Git commit SHA",
     "reference": "Actual private independent review record reference",
     "disposition": "PASS"
   }
   ```

2. In the candidate's isolated, dependency-ready environment, run:

   ```sh
   python scripts/release_gate.py --review /private/path/review.json \
       --output /private/path/release-evidence.json
   ```

   The checker directly runs a fixed set of existing mock-transport and
   state-machine regressions plus the installer-gate regression, in an isolated
   test home, with fictional credentials and the candidate's own Python source.
   It refuses skipped/failed tests, dirty worktrees or changed revisions,
   and requires the matching independent review record. It records exact source
   and tested revisions, mandatory tests, counts, test report digest, review
   reference, and explicitly **not yet verified** native acceptance.
   A review reference is an operator attestation, not cryptographic proof of an
   independent reviewer. Keep the actual independent review and test output.
   This is not a security boundary against a hostile local administrator.

3. In the exact prepared checkout, with the same private evidence available,
   separately authorize the actual installation at an idle checkpoint, then run
   the documented installer mode with `--release-evidence /private/path/release-evidence.json`.
   Do not use source review or test success as installation permission.
   Preserve existing writer, publication flags, journals, and rollback.
   Only record the installed revision once the configuration and actual loaded
   process agree. Then verify the supported native acceptance/readback through
   the relevant operator procedure, under its own authorization. No live grade
   or comment write is required to qualify software offline.

## Timing and recovery invariants

- Approval expiry (actual authorization) is independent of the operation timer,
  transport deadline and the overall job budget. A client timeout never extends
  an authorization. Keep the existing source-owned timings in
  [Gradebook workflow](sdm-gradebook-workflow.md#timing-and-freshness); verify
  host-installed timeout values instead of copying a different host's values.
- The admission-lock tests exercise a busy-then-free handoff before any network
  call, without weakening the fresh worker heartbeat requirement. A still-running
  original operation remains pending; do not spawn or send another.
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

This intentionally gates the local **gradebook configuration installer** and
its three update modes. It does not automatically gate arbitrary manual
checkout changes, general package builds, CI, independently installed native
owner adapters or other MCP server entrypoints. No GitHub Actions or branch
protection is changed. Further adoption coverage must qualify the relevant
existing entrypoint separately, rather than claiming this check proves all
installations. The published Control Room should display verified source,
tested, installed and native-result status separately; it is not a runtime
dispatcher or additional release authority.
