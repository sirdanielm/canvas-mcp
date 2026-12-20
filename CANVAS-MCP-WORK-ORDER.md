# Canvas MCP work orders

**Paused on December 18, 2026.** Resume only on a new operator request.
Start with order 1. No implementation, deployment, classroom changes, paid
calls or background jobs are authorized by this document.

## Goal

Let an educator accomplish routine Canvas work through MCP with fewer manual
lookups. Make it clear what a connection can do, what it actually checked and
which actions still need a browser or separate approval. Keep reviewed tools
and their tests on GitHub through future upstream updates.

## Saved checkpoint

| Observation | Verified value |
| --- | --- |
| [Fork main](https://github.com/sirdanielm/canvas-mcp/commit/317a7c3a0d85569c9e8d96497b4ebd1c63841e74) | `317a7c3` |
| [Upstream main](https://github.com/vishalsachdev/canvas-mcp/commit/e2dfe533564c330bc550b383262f8a6433f40969) | `e2dfe53`, including v1.20.0 and later fixes |
| Common ancestor | `d1cf64250f2b693855c6e14c0534b9f5b60e874b` |
| Unique commits | 408 on the fork and 116 upstream |
| Trial merge | 30 conflicted paths. The working files matched Git’s automatic merge output. The trial was aborted before manual edits. |

The fork and upstream remain separate. No implementation was tested or
installed. Recheck all tips, branch rules and open work on resume.

## 1. Integrate upstream without losing fork behavior

- Start on a clean development branch from fresh fork main. Fetch both
  remotes, compare the merge base and run `git merge-tree --write-tree`
  against the two tips before integrating. Keep operational checkouts and
  private files untouched. Follow [repository maintenance](docs/repository-maintenance.md).
- Review the planner, submission status, course matching, private export,
  content visibility and optional media changes. Keep optional adapters off
  by default. Reconcile the server registry, tool policy, role tests, manifest,
  operator guidance and workflow permissions together.
- Review automatically merged grading logic as carefully as conflicts.
  Upstream can replace some earlier machine-entered grades automatically.
  Preserve existing scores, excusals, teacher approval, attempt checks,
  uncertain-send handling and independent readback. Test zeros, resubmissions,
  duplicate or missing records and incomplete reads with fictional data.
- Preserve the fork’s explicit write allowlists, separate draft and writer
  profiles, and GET/EDIT protections. Keep upstream-specific publication,
  scheduled jobs and paid reviews inactive.

**Done when** the reviewed merge retains the upstream tip in its ancestry,
the fork’s critical workflows pass isolated tests, and every intentional
divergence is documented. Record the PR, resulting commit and check results.

## 2. Make the right tool easy to find

- Compare the actual tools listed by each supported profile with the
  manifest and the operator guide. Distinguish disabled, absent and
  separately configured capabilities. A listed tool conveys no approval.
- Improve `search_canvas_tools` so plain-language requests lead to usable
  tools. Label optional TypeScript references when execution is unavailable.
  Keep discovery local and preserve compatibility with existing callers.
- Map common tasks to exact tools, input requirements, verification steps
  and honest fallback guidance. Prioritize frequent work with low exposure
  and few API calls. Reuse existing implementations first.

**Done when** representative educator questions find the correct available
route in a synthetic MCP session, including read-only and restricted profiles,
and unsupported requests identify the missing capability without a write.

## 3. Close the most useful browser gaps

Validate these candidates against the refreshed inventory before building.

| Educator question | First candidate | Evidence required |
| --- | --- | --- |
| What is due this week, and for which sections? | Course calendar, assignment groups, due dates and overrides | Local time zone, date scope, distinct section overrides, unknown or incomplete coverage |
| What will students actually see? | Module, item and linked assignment or quiz visibility audit | Separate publication and availability states, exact links, unresolved targets |
| What still needs review? | Aggregate grading and submission workload | Distinguish ungraded, missing, excused, resubmitted and graded but unposted work without exposing individual records |
| Which quizzes need attention? | Educator quiz inventory and settings | Distinguish Classic and New Quizzes, report unavailable settings and avoid answer keys |

Deliver one useful end-to-end read at a time. Resolve course identity strictly,
bound request volume, follow valid pagination and disclose missing coverage.
Fence Canvas-authored text. Never infer a zero, visibility or completeness
from unavailable evidence. Keep writes in the existing approved routes.

## 4. Prove and preserve the tools

- Use isolated synthetic fixtures and a controlled HTTP transport. Exercise
  success, mixed roles, denied access, malformed or repeated pagination,
  partial failure, stale attempts and zero unintended writes. Verify each
  change through the MCP client as well as the underlying function.
- Follow [development checks](CLAUDE.md). Update the human and machine tool
  catalogs, agent guide and site facts. Run focused tests, the full applicable
  suite, Ruff, mypy and site checks. Run the TypeScript build and tests when
  affected. Require registry and manifest parity to catch lost tools.
- Preserve each increment in a reviewed GitHub PR. Verify required checks
  against the exact revision and read back merged source. Record which
  version each profile exposes separately from source status.
- Before connecting to live Canvas, confirm that your institution authorizes
  the intended use and that Instructure authorizes both the API use and this
  MCP deployment. Check sections 3(a) and 3(j) of the
  [Instructure API Policy](https://www.instructure.com/policies/canvas-api-policy).
  Coordinate any separately authorized installation at an idle checkpoint
  with rollback and fresh tool-list verification.

**Final acceptance** is a short task-by-task comparison of MCP coverage,
remaining browser steps, and observed time or request savings. Distinguish
fixture-tested, merged, installed and live-verified behavior.
