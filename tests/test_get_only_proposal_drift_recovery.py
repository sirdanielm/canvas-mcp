"""Fictional applied GET recovery through the normal worksheet worker."""

import json

import pytest
from test_gradebook_get_only_worker import scenario as scenario
from test_gradebook_worker_integration import literal, set_literal

from canvas_mcp.gradebook.client import GradebookError
from canvas_mcp.gradebook.native import _state
from canvas_mcp.gradebook.worker import GET_ACTION, queue_metadata


async def hold_on_proposal_change(scenario):
    worker, google, source, request, _ = scenario
    request["action"] = GET_ACTION
    google.raw["developerMetadata"][0]["metadataValue"] = json.dumps(request)
    tab = next(sheet for sheet in google.raw["sheets"] if sheet["properties"]["title"] == "Reference")
    tab["properties"]["title"] = "Grader Proposals"
    sid = tab["properties"]["sheetId"]
    original_send = google.send_preflighted_batch

    async def send_with_later_proposal_edit(requests):
        result = await original_send(requests)
        set_literal(google.raw, sid, 1, 1, 50)
        return result

    google.send_preflighted_batch = send_with_later_proposal_edit
    assert (await worker.step())["state"] == "UNCERTAIN"
    assert len(google.grade_batches) == 1
    return worker, google, source, request["id"], sid


@pytest.mark.parametrize("lost_response", [False, True])
async def test_applied_recovery_preserves_proposals_and_unblocks_queue(scenario, lost_response):
    worker, google, source, request_id, sid = await hold_on_proposal_change(scenario)
    before, reads = _state(google.raw), len(source.requests)
    markers = queue_metadata(google.raw)
    review = await worker.reconcile_get_proposal_drift(request_id)
    assert review["state"] == "REVIEW_REQUIRED"
    assert queue_metadata(google.raw) == markers
    assert worker.journal.get(request_id)["status"] == "UNCERTAIN"
    assert review["report"]["proposal_drift"]["changed_cells"] == 1

    original_batch = google.batch
    if lost_response:
        async def batch_then_lose_response(requests):
            await original_batch(requests)
            raise TimeoutError("Fictional lost metadata response")

        google.batch = batch_then_lose_response
    result = await worker.reconcile_get_proposal_drift(request_id, review["approval_digest"])

    assert result["state"] == "RECONCILED_APPLIED"
    assert result["full_workbook_verified"] is False
    assert result == await worker.reconcile_get_proposal_drift(request_id, review["approval_digest"])
    assert result["grade_writes"] == result["canvas_writes"] == 0
    assert _state(google.raw) == before and literal(google.raw, sid, 1, 1) == 50
    assert len(google.grade_batches) == 1 and len(source.requests) == reads
    assert not worker.journal.unresolved()
    assert worker.journal.get(request_id)["payload"]["finalized"] is True
    assert not {"request", "claim", "applied"} & queue_metadata(google.raw).keys()
    assert (await worker.step())["state"] == "IDLE"
    google.batch = original_batch
    new_request = google.enqueue()
    assert new_request["id"] != request_id
    assert (await worker.step())["state"] == "VERIFIED"
    assert len(google.grade_batches) == 2


@pytest.mark.parametrize("change", ["proposal_after_review", "proposal_protection", "working", "edit_merge", "named_range", "missing_marker"])
async def test_recovery_refuses_stale_or_protected_changes(scenario, change):
    worker, google, _, request_id, sid = await hold_on_proposal_change(scenario)
    review = await worker.reconcile_get_proposal_drift(request_id)
    if change == "proposal_after_review":
        set_literal(google.raw, sid, 1, 1, 51)
    elif change == "proposal_protection":
        tab = next(s for s in google.raw["sheets"] if s["properties"]["sheetId"] == sid)
        tab["protectedRanges"].append({"protectedRangeId": 12345, "range": {"sheetId": sid}})
    elif change == "working":
        set_literal(google.raw, 2, 6, 3, 19)
    elif change == "edit_merge":
        tab = next(s for s in google.raw["sheets"] if s["properties"]["sheetId"] == 2)
        tab["merges"] = [{"sheetId": 2, "startRowIndex": 6, "endRowIndex": 8}]
    elif change == "named_range":
        google.raw["namedRanges"] = [{"namedRangeId": "fictional", "name": "Fictional", "range": {"sheetId": 2}}]
    elif change == "missing_marker":
        applied_id = queue_metadata(google.raw)["applied"]["metadata_id"]
        google.raw["developerMetadata"] = [
            item for item in google.raw["developerMetadata"] if item["metadataId"] != applied_id
        ]
    markers = queue_metadata(google.raw)
    with pytest.raises(GradebookError):
        await worker.reconcile_get_proposal_drift(request_id, review["approval_digest"])
    assert queue_metadata(google.raw) == markers
    assert worker.journal.get(request_id)["status"] == "UNCERTAIN"
    assert len(google.grade_batches) == 1


async def test_cleanup_timeout_before_commit_retains_hold_and_never_retries(scenario):
    worker, google, _, request_id, _ = await hold_on_proposal_change(scenario)
    review = await worker.reconcile_get_proposal_drift(request_id)
    calls = 0

    async def lose_request_before_commit(_requests):
        nonlocal calls
        calls += 1
        raise TimeoutError("Fictional unapplied metadata cleanup")

    google.batch = lose_request_before_commit
    for _ in range(2):
        with pytest.raises(GradebookError, match="cleanup is unconfirmed"):
            await worker.reconcile_get_proposal_drift(request_id, review["approval_digest"])
    assert calls == 1 and len(google.grade_batches) == 1
    assert worker.journal.get(request_id)["status"] == "UNCERTAIN"
    assert "applied" in queue_metadata(google.raw)
