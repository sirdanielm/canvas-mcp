# Canvas MCP reliability: read-first operator runbook

**Goal:** make a precise, authorized Canvas operation work from chat without
occupying the teacher's browser. Never upload a gradebook CSV. Private CSV
exports used for comparison are not write inputs.

## The two connections

The chat host launches a local MCP server on the connected Mac. MCP describes
the tools and carries a structured call to that process. The process then
connects to the school's Canvas API with its existing institution-approved
credential. A successful MCP tool listing proves only the first connection.
The Canvas identity check proves the second. Neither approves a grade write.

Read, preview, and publish are separate lanes. Use [the established writer
profiles](OPERATOR-MANUAL.md#individual-canvas-scores-and-feedback) for their
qualified cases; use read-only MCP for everyday observations. If no appropriate
MCP read exists, a scoped authenticated GET is preferable to using Chrome. The
[Grade Change Log API](https://developerdocs.instructure.com/services/canvas/resources/grade_change_log)
is the example: query only the exact course and time window, follow every page,
and keep the raw log private. An account's grader ID alone does not distinguish
teacher clicks from an assistant action with the same credentials.

## Safe cold-start check

Run the check in the same Dottie session and on the same Mac that will do the
work. Do not substitute success in a terminal, a long-lived desktop process,
or another computer for success in that route.

1. Confirm the Mac is attached, the pinned profile and interpreter resolve,
   and the session is freshly started with sends disabled. Verify the profile
   and exact tool inventory through the real MCP client; an old tool inventory
   can survive a source update. Keep stdout for MCP messages and logs on stderr.
2. Call `writer_status(check_connection=true)`; retain only version/profile,
   host class, transport, result code, duration, and whether writes were
   disabled. A minimal approved self-profile GET can isolate Canvas
   authentication from tool discovery. Do not print values of environment
   variables, credentials, network routes, or any student records. Keep
   credential resolution in the existing Keychain-backed launcher.
3. Classify the result instead of "MCP broken":

   | Symptom | First check; do not change grades |
   | --- | --- |
   | No connection, no tools | Mac attachment, absolute approved interpreter, process exit/stderr, and negotiated protocol. |
   | Tools listed, Canvas unavailable | Compare the approved parent and launched child network-route availability without printing values. An isolated diagnostic may carry only the runtime-approved HTTP(S) proxy and no-proxy variables to the child. No permanent export, hard-coding, alternative proxy, permission widening or token replacement. |
   | Canvas 401 or 403 | Check configured school/identity and required permission for the requested endpoint. A stdio host's generic authentication label is not the Canvas credential test. |
   | Read passes, write tool absent | Correct for the read-only profile; do not broaden the allowlist. Verify the separate profile and documented eligibility for the authorized operation. |
   | Canvas rate limits | Bound read concurrency and honor Canvas guidance; retry reads with bounded backoff. An uncertain write is reconciled, not blindly retried. |
   | Mac unavailable or profile differs | Mark the operation held and leave Chrome alone. Never fall back to an import. |

**Observed Dec. 11:** two fresh write-disabled spawns exposed the same six
tools. The normal child reported Canvas unavailable and the isolated child with
the existing runtime route reported ready. This reproduced the distinction
between tool discovery and real Canvas connectivity. It did not alter any
connection settings. A separately scoped incident-repair server did make
successful Canvas writes; the success of that session does not make the
ordinary cold-start path reliable.

## Precise grade delivery (after separately qualifying the write lane)

- Bind exact Canvas course, assignment and user IDs, active enrollment, current
  submission attempt and score, score visibility, points possible, and current
  excusal/status. Do not infer a submission from a copied blank template.
  Record observed zero, blank and excusal as distinct states.
- Preview just the intended score values and bind approval to the immutable
  exact target list. A digest is a binding, not authority. Set whole points
  under the teacher's policy. Reject out-of-bounds values: Canvas accepts points
  above its maximum as extra credit, so the service cannot catch every typo.
  Default to no decreases. No blank-as-clear, feedback, excusal, SIS passback,
  provider-managed assignments, paper/null attempts or stale-attempt carryover
  in this first numeric lane. Other approved operations need their own qualified
  lane. Missing rows are no-ops. If something changed since preview, hold it.
- Use only the approved score field for the exact target. Save a durable intent
  before calling the writer. Independently GET the exact result and all affected
  assignment columns, including excusals and other protected state. A success
  response alone is not proof. Preserve held/unknown receipts; reconcile via
  GET and stop rather than replay. Never undo an unrelated concurrent edit.
- **First real run: one cell in the entire approved plan.** The
  [exact-score candidate](https://github.com/sirdanielm/canvas-mcp/pull/113)
  checks entire columns at chunk completion, not after each write within a
  chunk. Do not feed it more than that one cell before proving isolated
  before/after evidence. Wait for a real, separately approved grade; never post
  a fictitious canary to a student. Keep the operator-owned write configuration
  and exact allowlist separate from normal read-only access.

## What would count as reliable

1. Repeat clean, write-disabled cold starts from at least two independent Dottie
   sessions, including reattachment to the Mac. In each, prove **both** MCP tool
   discovery and Canvas identity through the same pinned launch path, without
   Chrome or an improvised shell fallback. Archive aggregate, redacted results.
2. Test the same operator path end to end with fictional data and an actual MCP
   host/stdio subprocess, checking omission, changed attempt, incorrect bounds,
   same advice already present, timeout/reconcile and unintended-row detection.
   No live grade updates during development.
3. After review, commissioning and distinct teacher approval, verify a real
   one-cell operation and full column readback. Run a second independent
   approved case from a fresh session before claiming routine readiness. When
   keeping score, distinguish requested, skipped, held, unverified, and
   independently verified. Keep UTC timestamps and display New York local time.
   Treat launcher/SDK/config changes as reasons to repeat the read-only checks.

The local Mac is still part of this route. A later connected remote design would
need a district-approved OAuth and hosting agreement; hosting is not necessary
to fix the known local launcher failure.

## What other implementations show

- [Canvas MCP upstream](https://github.com/vishalsachdev/canvas-mcp): exact
  tool allowlists, per-client configuration, restart and re-list after
  configuration changes. A whole-tool permission is not an exact grade approval.
- [Independent Canvas LMS MCP](https://github.com/bruchris/canvas-lms-mcp):
  redacted configuration doctor and distinct local stdio, hosted and OAuth
  profiles. Useful pattern, not a recommendation to install or share tokens.
- [Read-only Canvas MCP example](https://github.com/zwanner/canvas-mcp-server):
  bounded pagination/concurrency and fixture tests through an actual MCP round
  trip, without a live token. Useful testing pattern, not production-write proof.
- Primary references: [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports),
  [MCP tool discovery and confirmation](https://modelcontextprotocol.io/specification/2025-11-25/server/tools),
  [Canvas authentication](https://developerdocs.instructure.com/services/canvas/oauth2/file.oauth),
  [submission score and excusal fields](https://developerdocs.instructure.com/services/canvas/resources/submissions),
  [Canvas pagination](https://developerdocs.instructure.com/services/canvas/basics/file.pagination),
  and [Canvas throttling](https://developerdocs.instructure.com/services/canvas/basics/file.throttling).
