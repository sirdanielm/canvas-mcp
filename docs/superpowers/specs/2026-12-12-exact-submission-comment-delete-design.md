# Proposal for removing one teacher-authored submission comment

This is a design for review only. It adds no tool or permission. Leave removal
disabled. Approval to post a score, create feedback or edit a comment never
authorizes removing one.

## Scope and existing controls

Keep this operation separate from the numeric adapter and the existing
[comment editor](../../../src/canvas_mcp/gradebook/comment_edit.py). Review
[Publisher._comment_scope and comment_state](../../../src/canvas_mcp/gradebook/publish.py)
for reusable owner and protected-state checks. Reuse the owner-bound store,
ledger and target lock. If an existing check assumes an append operation,
extract a pure admission check instead of invoking an append with dummy text.

The proposed profile would offer a private preview, one separately confirmed
removal and read-only reconciliation. Exclude bulk operations, search by text,
wildcards, arbitrary URLs, cookies and automatic retries. Take the origin,
course aliases, authenticated teacher and approval authority from trusted
configuration.

## Admission and delivery

1. Match the course, assignment, learner, submission, current attempt,
   submission time, exact comment ID, author, literal text and digest of the
   complete comment against a fresh, complete submission read. Check teacher
   identity and course scope independently. Require exactly one match by ID
   and an unambiguous attempt. Hold missing or duplicate IDs, incomplete
   coverage, wrong authors, group work, anonymous or moderated submissions,
   drafts, hidden comments, attachments and media. An absent target needs
   no removal.
2. Show the exact target and escaped text only in the authorized private
   preview. Require the teacher's explicit approval for that removal before
   expiry. A digest alone grants no authority. Under the target lock, repeat
   the complete read and hold any changed identity, comment, grade, excusal,
   late status or other protected state.
3. Commit durable intent before sending. Key the replay guard to the action,
   configured origin and exact target identifiers including the comment ID.
   A renewed preview or changed digest must never create a second send.
   Allow a single bodyless request to the fixed
   [Canvas submission comment endpoint](https://developerdocs.instructure.com/services/canvas/resources/submission_comments).
   Reject redirects. Never send grade, comment, attachment or posting fields.
4. Independently reread the submission. Verify that only the intended comment
   disappeared and all other comments, grades and protected fields stayed
   unchanged. Permit only specifically qualified system clock changes.
   A timeout, ambiguous response, crash after intent, loss of visibility,
   partial result or changed neighbor requires read-only reconciliation.
   Report an observed end state separately from attribution of the change.

Do not assume that URL segments enforce membership or that a final read
prevents concurrent changes. Check both assumptions against the target
[controller](https://github.com/instructure/canvas-lms/blob/master/app/controllers/submission_comments_api_controller.rb)
before implementation. If the required race protection cannot be established,
keep removal disabled.

## Evidence required before adoption

Exercise the registered candidate through stdio in an isolated store and
ledger with fictional data and intercepted HTTP. Verify that the standard
profile exposes no removal tool. Assert zero removals for each hold above,
expired approval and stale previews. Check the exact request and independent
readback on success. Test redirects, server errors, lost responses, process
restart and regenerated previews. Every uncertain or completed operation
must block another send. Keep private text and identifiers out of telemetry,
source control and test fixtures. Review the proposed seven-day diagnostic
retention separately from the durable replay guard. Expiring diagnostics
must never permit a repeat operation.

Require separate authorization for any dedicated non-student sandbox
qualification of permissions, response fields and attempt attribution.
Installation, registration and live use require their own decisions.
