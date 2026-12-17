"""Fictional Link headers for gradebook collection and single-page evidence."""

import httpx
import pytest

from canvas_mcp.gradebook.client import GradebookClient, GradebookError
from canvas_mcp.gradebook.ledger import Ledger
from canvas_mcp.gradebook.publish import comment_state
from canvas_mcp.gradebook.store import Store
from canvas_mcp.gradebook.text_comment_delivery_v4 import TextCommentDelivery
from canvas_mcp.gradebook.unit1_canvas_protocol import CanvasTarget

ORIGIN = "https://school.example"
PATH = "/courses/12/assignments"


@pytest.mark.parametrize(
    "header",
    [
        '<?page=2>; rel="NeXt"',
        "<?page=2>; ReL = nExT",
        '<?page=2>; rel="last  next"',
        '<?page=2>; title="one, two"; rel=next',
        '<?page=1>; rel=current, <?page=2>; rel="next last"',
    ],
)
async def test_next_relation_across_link_fields(header):
    requests = []

    def handle(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                200,
                json=[],
                headers=[("Link", "<?page=1>; rel=first"), ("Link", header)],
            )
        return httpx.Response(
            200, json=[{"id": 2}], headers={"Link": "<?page=1>; rel=prev"}
        )

    client = GradebookClient(ORIGIN, "fake", httpx.MockTransport(handle))
    try:
        assert await client.pages(PATH, {"per_page": 100}) == [{"id": 2}]
        assert [r.url.query for r in requests] == [b"per_page=100", b"page=2"]
        assert all(
            r.method == "GET" and r.url.path == "/api/v1" + PATH for r in requests
        )
    finally:
        await client.close()


@pytest.mark.parametrize(
    "links",
    [
        ["<?page=2>; rel=next", '<?page=3>; rel="NEXT"'],
        ['<?page=2>; rel="Next next"'],
        ["<?page=2>; rel=next, <?page=3>; rel=next"],
        ["<?page=2>; rel=next; rel=last"],
        ["<?page=2>; rel=next,"],
        ["<?page=2>; rel=next, broken"],
        ['<?page=2>; rel="next'],
        ["<>; rel=next"],
        ["<?page=2>; anchor=elsewhere; rel=next"],
        ["<https://[invalid>; rel=next"],
        ['<https://elsewhere.example/private>; rel="last NEXT"'],
        ["<?per_page=100>; rel=next"],
    ],
)
async def test_ambiguous_or_invalid_continuation_never_returns_partial_data(links):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200, json=[{"id": 1}], headers=[("Link", v) for v in links]
        )

    client = GradebookClient(ORIGIN, "fake", httpx.MockTransport(handle))
    try:
        with pytest.raises(GradebookError, match="pagination") as held:
            await client.pages(PATH, {"per_page": 100})
        assert len(requests) == 1
        assert "private" not in str(held.value)
    finally:
        await client.close()


@pytest.mark.parametrize("rel", ["NEXT", "prev first", "last Next"])
async def test_single_page_comment_check_rejects_partial_evidence(tmp_path, rel):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={}, headers={"Link": f'<?page=2>; rel="{rel}"'})

    client = GradebookClient(ORIGIN, "fake", httpx.MockTransport(handle))
    root = tmp_path / "local"
    delivery = TextCommentDelivery(
        client, Store(root), Ledger(root), {}, canonical_root=root
    )
    try:
        with pytest.raises(GradebookError, match="INCOMPLETE_OR_PAGINATED_GET"):
            await delivery._get("/courses/12")
        assert len(requests) == 1 and requests[0].method == "GET"
    finally:
        await client.close()


@pytest.mark.parametrize("page", [1, 2])
@pytest.mark.parametrize("rel", ["Next last", "PREV", "previous"])
async def test_comment_state_never_certifies_partial_coverage(page, rel):
    requests = []

    def handle(request):
        requests.append(request)
        headers = {"Link": f'<?page=2>; rel="{rel}"'} if len(requests) == page else {}
        return httpx.Response(200, json={}, headers=headers)

    client = GradebookClient(ORIGIN, "fake", httpx.MockTransport(handle))
    try:
        with pytest.raises(GradebookError, match="completeness is unverified"):
            await comment_state(client, CanvasTarget(ORIGIN, "12", "21", "101"))
        assert len(requests) == page and all(r.method == "GET" for r in requests)
    finally:
        await client.close()


async def test_repeated_page_uses_the_actual_http_request_url():
    requests = []

    def handle(request):
        requests.append(request)
        if len(requests) > 2:
            return httpx.Response(200, json=[])
        cursor = "%C3%A9" if len(requests) == 1 else "é"
        link = f"<?cursor={cursor}>; rel=next".encode()
        return httpx.Response(200, json=[], headers=[(b"Link", link)])

    client = GradebookClient(ORIGIN, "fake", httpx.MockTransport(handle))
    try:
        with pytest.raises(GradebookError, match="repeated a page"):
            await client.pages(PATH)
        assert len(requests) == 2
    finally:
        await client.close()
