# Repository and local tooling maintenance

Maintain reviewed source without losing operational work or recovery evidence.
This document describes current practice and records useful context; it is not
a fixed plan or a veto on a later user-directed change. When guidance becomes
stale, update it alongside the work and preserve the relevant security, privacy,
access and review requirements. Current instructions and verified source take
precedence over historical plans and status snapshots.
The [current goals and status](goals-and-status.md) records source and installed
capabilities separately. Repository publication, installation, service restart,
workbook refresh and classroom delivery are separate actions.

## Maintained source and ownership

The maintained branch is fork
[`main`](https://github.com/sirdanielm/canvas-mcp/tree/main).
`feature/sdm-authoring` is an installation-compatible branch, synchronized only
after reviewed promotion and safe reconciliation of its operational overlay.
Read [Actions](https://github.com/sirdanielm/canvas-mcp/actions) for validation of
the exact candidate; a passing branch check is not installed parity.

Canvas owns identity/attempt targeting, GET/EDIT integrity, transport gates and
installed Canvas services. LocalGrAss owns shared local tools and review;
GrAss and sdmGrAss retain their domain engines and policy contracts. The
[grading direction](goals-and-status.md#grading-flow) joins both intake lanes to
lane-appropriate proposals. The authenticated Unit 1 EDIT transfer is source-accepted;
the reusable ordinary participation receiver is maintained source from
[PR52](https://github.com/sirdanielm/canvas-mcp/pull/52). Private reader pins,
owner bindings and exact installation/target qualification remain separate.
Git maintenance clears no source, teacher-review or delivery hold.

## Upstream integration

The merge of [upstream 40074bd](https://github.com/vishalsachdev/canvas-mcp/commit/40074bdd9d8d48990b54903f85663a8b18775342)
into the fork at `2f4ae47` keeps both histories. The fork carries these decisions
forward when comparing future upstream changes.

- Use the planner in student and combined profiles. Validate course IDs and
  restrict links to the caller's Canvas course. Keep runtime identity, draft
  validation, conditional description edits, private exports from PR #131,
  and the fork's separate gradebook and writer profiles.
- Include upstream's optional Kaltura gallery and caption readers. Both
  default to off. Enabling them for the general server has no effect on
  the separate authoring profiles. External captions may contain personal
  information. See [media access](../tools/README.md#optional-kaltura-media-gallery).
- Check every general grading target before sending. Report held request
  positions together once the complete read is verified. Preserve all prior
  grades, including zeros. A missing grader or an earlier timestamp cannot
  establish permission to replace a grade. The general tools have no approved
  replacement binding. Keep later attempts and uncertain outcomes for review.
  Another grader could still edit Canvas between a read and a write.
  See [rubric behavior](rubric-api-behavior.md#assessments-and-grades).
- Carry over the Docker image digest, Node type definitions, pinned action
  revisions, alternate CLI name and historical hosted setup guidance. Keep
  local security constraints, release numbering, trigger conditions, review
  rules, permissions and write allowlists. The upstream site publishing
  schedule would deploy and write to the default branch. It stays upstream
  along with project branding, usage statistics and upstream task history.
  Preserve local hooks and triage records. Derive tool counts from this
  fork's manifest.

## Settings evidence

Use the existing private operator/d0t ledger; do not create a competing public
runtime or approval registry. Record verification time, source revision, owner
and unknowns for each evidence class:

| Evidence | Maintained reference and limit |
| --- | --- |
| GitHub governance | Inspect current active rules; a protected flag or workflow comment does not prove enforcement. |
| Automation | [Workflow inventory](../.github/workflows/README.md) describes triggers, not credentials or authority to run them. |
| MCP configuration | [Environment template](../env.template), [overlay limitations](../config/overlays/README.md); unsupported flags implement no control. |
| Gradebook source settings | [Worker limits](sdm-gradebook-worker.md#limits-and-tradeoffs), [reference allocation](gradebook-reference-limits.md), [timing](sdm-gradebook-workflow.md#timing-and-freshness); constructor defaults can differ from launcher overrides. |
| Loaded installation | Keep exact configuration and current process observations privately; a file or old receipt alone is not loaded-runtime proof. |

Attribute a failure to a limit only when the exact operation supports it.
Changing a client timeout does not renew an approval, cancel a remote write or
clear uncertainty. Documentation reconciliation changes no setting.

### MCP process ownership and adoption

Count configured profiles, running MCP server processes and the background
gradebook worker separately. Multiple host-owned stdio connections can retain
copies of the same authoring or gradebook profile across chat/agent sessions;
their count is not an assignment count or evidence that each copy is busy.
Changing startup paths does not prove that retained connections reloaded them.

Before cleanup, match exact process/start identity, parent, working directory,
transport pipe peers and startup attestation. A sleeping process, an old runtime
path or `/dev/null` on descriptor zero alone does not prove it is orphaned; the
actual transport may use other descriptors. Preserve the separate worker and
its journal. Use a supported host reload at an agreed idle checkpoint; if that
control is unavailable, record the affected host-reset hold. Do not replace it
with broad process-name kills or hidden host control. Project-scoped MCP
configuration can reduce unrelated startup copies, but first qualify all
intended teaching-project routes rather than globally disabling needed access.

Local worker diagnostics scan at most the existing five-megabyte private log
bound for its latest unambiguous startup. This costs a bounded local file read
instead of trusting a potentially stale header sample. Incomplete, malformed,
changing or oversized logs provide no startup pin. Neither that pin nor recent
telemetry proves liveness: verify the actual service PID/arguments and a fresh,
advancing operation-specific heartbeat independently.

## Reviewed promotion

1. Read current branches, worktrees, upstream containment and actual dirty
   files. Compare advertised remote heads (`git ls-remote --heads origin`) with
   local/tracking refs; stale tracking refs are not server evidence. Identify
   MCP/LaunchAgent runtime paths and active operations before changing a checkout.
2. Preserve exact tracked/untracked changes, ignored evidence and recoverable
   history separately. Verify the snapshot and retain recovery references.
3. Keep one active promotion candidate from the reviewed base. Compare intended
   source changes by bytes and behavior, retain unique commits and resolve stale
   duplicate guidance against current receipts. Separate portable source from
   private owner bindings and runtime overlays; do not publish ignored dependencies
   merely to make an operational checkout clean. Shared local tools are coordinated
   with LocalGrAss; Canvas services and installed targets remain owned here.
4. Validate the exact candidate with the repository's existing commands, using
   dummy credentials and offline fixtures. Review privacy, documentation and
   source compatibility, then use a reviewed branch and PR.
5. After merge, verify remote/local revisions and applicable checks. Synchronize
   a retained checkout only when its preserved overlay can be reconciled safely.
   Fetch remote changes before integrating and push only the reviewed intended
   commits. Prefer clean fast-forwards; preserve divergent work for explicit
   reconciliation. Do not force-push, reset away work or prune branches merely
   to make a checkout appear synchronized. For a requested branch cleanup,
   compare each advertised GitHub tip with current `main`, retain branches with
   unique or operational work, and verify a private recovery bundle first. Remove
   a merged remote branch only with an exact-tip lease so a concurrent update
   prevents deletion; then refresh remote-tracking refs and verify the result.
6. Plan installation separately with the runtime owner at an idle checkpoint.
   Record exact adopted hashes and readback. Follow the
   [worker runbook](sdm-gradebook-worker.md); never restart shared MCP processes
   blindly or clear a delivery hold through Git operations.

Routine development under an existing request covers isolated branches,
worktrees, local commits and the requested PR workflow without repeated approval.
Begin independent files immediately; notify owners and wait only for an actual
overlapping writer or an essential unresolved decision. A held runtime or private
case does not prevent independent source fixes and reviewed closeout.

### Ordinary writer closeout check

On December 2, 2026, the operator tested an offline comparison to see whether
the ordinary writer installation changed during repository maintenance. A
snapshot matched an immediate comparison on the same installation. That result
covers the interval beginning with the snapshot.
[PR #100](https://github.com/sirdanielm/canvas-mcp/pull/100).

To make the same comparison on a POSIX installation with Python 3.11 or later,
set `receipt` to a new file path in a private directory. These examples use the
same copy of the [checker](../scripts/check_writer_closeout.py) both times.

```sh
python3 scripts/check_writer_closeout.py snapshot "$receipt"
# Repeat after the maintenance being compared.
python3 scripts/check_writer_closeout.py verify "$receipt"
```

The checker compares the registered command and arguments with the installed
attempted-submission profile. It checks the interpreter and file pins, the
permissions of private binding files, and the contents of the release's
`src/` and `scripts/` directories and the skill's `scripts/` directory.
The owner-only receipt stores component digests. Verification exits nonzero
when the observed components differ or required evidence is unavailable.

Both commands run offline. A match establishes what the checker observed on
disk. The running session, the assignment's grading mode and its late policy
have their own evidence in the writer workflow.

## Optional session briefing

GitHub activity is not a startup or resume prerequisite. The tracked Claude
settings install no automatic network hook. When recent issue/PR context is
relevant, run `python3 scripts/github_session_brief.py --print` on demand, reuse a current
briefing, or inspect the exact issue/PR directly. A briefing failure holds only
that optional context fetch; continue work supported by available source.

An operator who wants an automatic briefing may enable the existing command in
their private client hook configuration. Keep it bounded and optional, avoid
running it on every resume, and retain actual tool/network policy. This source
change does not edit an installed client's private configuration.

## Retention and privacy

The primary checkout holds the common Git directory for linked worktrees.
Preserve the operational authoring checkout and its private runtime overlay;
private launcher dependencies, exact owner bindings and receipts remain
separate from portable source review. Operational checkouts referenced by MCP
configuration or LaunchAgents remain in place. A review checkout is eligible
for retirement only after fresh ancestry and file inspection, verified recovery
and dependency checks. Preserve ignored ledgers, baselines, results and
unresolved operations before archiving a managed worktree. The archive must
preserve unique commits and dirty files, with ignored files copied separately
and their recovery verified before retirement. Record a successor for
superseded review checkouts and status documents. Archived receipts retain
their original bytes and timestamps. Missing upstreams, detached heads and
opaque unreachable objects are retention holds, not deletion instructions.

Before an authorized retirement, record exact ref names and tips and verify a
private recovery bundle. Preserve staged/unstaged changes, untracked files and
ignored evidence separately where applicable; a similar title, closed PR or
patch-only equivalence is not proof of zero unique commits. Archive a managed
worktree through its owning task. An unavailable attachment or unresolved
owner/pin is a retention hold. These checks grant no deletion authority.

A clean `main` checkout does not mean an operational checkout is clean or safe
for promotion. Test a preserved operational overlay in an independent clone,
resolve conflicts against current maintained guidance, and verify private files
by bytes. A Git bundle preserves committed refs, not ignored or untracked runtime
files; inspect and preserve those separately before retiring a checkout. Record
trial results separately from installed-runtime verification.

Keep credentials, student data, original evidence, manifests, backup patches and
operational receipts outside Git. `docs/` is also the website upload root:
Git ignore rules alone do not protect website uploads. Maintain corresponding
`docs/.assetsignore` exclusions and keep private backups outside that tree.
Report preserved local evidence, published branches and cleanup separately.

## Closeout and restart

Record the starting and ending inventory needed to explain the work and preserve
recovery evidence. When a comparable earlier closeout exists, use its scope and
counting rules to show meaningful changes; keep its dated baseline intact.
Distinguish newly discovered work from new growth, and retain relevant paths,
tips, ownership, preservation evidence and unknowns privately.

| Measure | Counting rule |
| --- | --- |
| Git stores and checkouts | Group linked worktrees by their resolved common Git directory; count independent clones separately. Include every registered checkout, including audit/review worktrees created during the pass, and distinguish missing paths and archived copies. |
| Dirty work | Count dirty checkouts and changed paths separately; state whether untracked counts represent files or collapsed directory entries. Preserve manual, untracked and ignored work; status counts are not recovery proof. |
| Branches | Count local labels per Git store, distinct tip IDs and demonstrated unique work separately. Duplicate labels, patch equivalence and ancestry answer different questions. |
| Remote state | Report advertised hosted heads, local remote-tracking aliases, open PRs/issues and recovery/archive/snapshot refs separately. Unverified or disabled issue tracking is unknown, not zero. |

Report material changes, actual retirements and the next useful consolidation;
identify unavailable comparisons rather than delaying independent work.

Record the maintained source revision, remaining operational overlay, installed
pins, retained recovery paths and unresolved operations separately. Retire
completed review worktrees after preservation and dependency checks; keep the
primary Git checkout and every active runtime target. A clean checkout is not a
reason to discard private work, rewrite receipts or activate source.

The next owner starts from the current source and installed bindings, identifies
one concrete task and its approval scope, and reuses retained evidence before
commissioning another read or run. A completed operation is closed; uncertain
operations use their existing reconciliation path. Paid calls, publication and
service changes retain their separate explicit gates.

Historical promotions, checkout inventories and paused scopes remain at
[fixed earlier guidance](https://github.com/sirdanielm/canvas-mcp/blob/16b06b5151c3595b043cb300e963b7de448ca738/docs/repository-maintenance.md)
and in private recovery receipts. A documentation merge grants no deployment,
paid-call or Canvas-write authority.

Portable promotion and private startup composition follow the [operational source boundaries](operational-source-boundaries.md). Retain the operational overlay until its owner separately qualifies adoption; source cleanup does not rewrite installed dependencies.
