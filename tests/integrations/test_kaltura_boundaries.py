"""HTTP boundary regressions; never contact a real LMS or media provider."""

import httpx
import pytest

from canvas_mcp.integrations import kaltura


@pytest.mark.parametrize(
    "url",
    [
        "http://kaf.example.edu/",
        "https://user:secret@kaf.example.edu/",
        "https://kaf.example.edu:444/",
        "https://kaf.example.edu/#secret",
    ],
)
def test_https_validation_rejects_credential_and_scheme_confusion(url):
    with pytest.raises(kaltura.KalturaIntegrationError):
        kaltura._require_https(url, what="Test URL")


@pytest.mark.parametrize("status", [302, 307, 308])
async def test_redirect_target_is_checked_before_any_request(status):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(
            status, headers={"location": "https://other.example.edu/"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(kaltura.KalturaIntegrationError):
            await kaltura._request(
                client,
                "GET",
                "https://kaf.example.edu/start",
                allowed_origins={"https://kaf.example.edu"},
            )
    assert seen == ["https://kaf.example.edu/start"]


async def test_post_body_is_never_replayed_to_another_origin():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://canvas.example.edu/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(kaltura.KalturaIntegrationError):
            await kaltura._request(
                client,
                "POST",
                "https://kaf.example.edu/start",
                data={"id_token": "secret"},
                allowed_origins={
                    "https://kaf.example.edu",
                    "https://canvas.example.edu",
                },
            )
    assert seen == ["https://kaf.example.edu/start"]


async def test_redirect_loop_is_bounded():
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(302, headers={"location": "/again"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(kaltura.KalturaIntegrationError):
            await kaltura._request(
                client,
                "GET",
                "https://kaf.example.edu/start",
                allowed_origins={"https://kaf.example.edu"},
            )
    assert len(seen) <= 6


async def test_large_response_is_refused(monkeypatch):
    monkeypatch.setattr(kaltura, "_MAX_RESPONSE_BYTES", 32, raising=False)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"x" * 33)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(kaltura.KalturaIntegrationError):
            await kaltura._request(
                client,
                "GET",
                "https://kaf.example.edu/start",
                allowed_origins={"https://kaf.example.edu"},
            )


async def test_missing_configuration_never_launches_canvas(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setenv("KALTURA_ENABLED", "true")
    monkeypatch.delenv("KALTURA_KAF_URL", raising=False)
    launch = AsyncMock()
    monkeypatch.setattr(kaltura, "make_canvas_request", launch)
    with pytest.raises(kaltura.KalturaIntegrationError, match="KALTURA_KAF_URL"):
        await kaltura.open_media_gallery(123, external_tool_id=45)
    launch.assert_not_awaited()


def session_for(client, html=""):
    return kaltura.KalturaMediaGallerySession(
        client,
        course_id=123,
        external_tool_id=45,
        kaf_origin="https://kaf.example.edu",
        channel_url="https://kaf.example.edu/channel/course/678",
        channel_html=html,
    )


@pytest.mark.parametrize("external_segment", [False, True])
async def test_segmented_caption_fallback_checks_every_segment(external_segment):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "/segmentDuration/10000/" in str(request.url):
            return httpx.Response(404)
        if request.url.path.endswith("a.m3u8"):
            first = (
                "https://foreign.example.edu/leak" if external_segment else "first.vtt"
            )
            return httpx.Response(200, text=f"#EXTM3U\n{first}\nsecond.vtt\n#EXT-X-ENDLIST\n")
        text = "One." if request.url.path.endswith("first.vtt") else "Two."
        return httpx.Response(
            200, text=f"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n{text}\n"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = session_for(client)
        if external_segment:
            with pytest.raises(kaltura.KalturaIntegrationError):
                await session._fetch_vtt("1_caption1", "temporary-ks", duration=600)
            assert len(seen) == 2
        else:
            vtt, fallback = await session._fetch_vtt("1_caption1", "temporary-ks", duration=600)
            assert fallback is True
            assert kaltura.vtt_to_text(vtt) == "One.\nTwo."
    assert all(url.startswith("https://cfvod.kaltura.com/") for url in seen)


async def test_caption_listing_reads_later_pages():
    from urllib.parse import parse_qs

    pages = []

    def handler(request):
        form = parse_qs(request.content.decode())
        page = int(form["pager:pageIndex"][0])
        pages.append(page)
        start, stop = (0, 50) if page == 1 else (50, 51)
        return httpx.Response(
            200,
            json={
                "totalCount": 51,
                "objects": [
                    {
                        "id": f"1_caption{i}",
                        "entryId": "0_abc123",
                        "status": 2,
                        "languageCode": "en",
                    }
                    for i in range(start, stop)
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        captions = await session_for(client)._caption_assets(
            "0_abc123", ks="temporary-ks", service_url="https://www.kaltura.com/api_v3"
        )
    assert pages == [1, 2]
    assert len(captions) == 51
    assert captions[-1].asset_id == "1_caption50"


@pytest.mark.parametrize("wrong_gallery", [False, True])
async def test_gallery_pagination_keeps_course_scope_and_limit(wrong_gallery):
    def entry(entry_id, gallery="678"):
        return f'<li class="galleryItem" aria-setsize="2"><a class="item_link" href="/media/t/{entry_id}/{gallery}">Lecture</a></li>'

    first = (
        entry("1_first")
        + '<script>startEndlessScroller("channelGallery", "/gallery-page");</script>'
    )
    seen = []

    def handler(request):
        seen.append(str(request.url))
        assert request.url.params["page"] == "2"
        return httpx.Response(
            200,
            json={
                "content": [
                    {"content": entry("0_second", "999" if wrong_gallery else "678")}
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = session_for(client, first)
        if wrong_gallery:
            with pytest.raises(
                kaltura.KalturaIntegrationError, match="different gallery"
            ):
                await session.list_entries(max_entries=2)
        else:
            entries, count = await session.list_entries(max_entries=2)
            assert [e.entry_id for e in entries] == ["1_first", "0_second"]
            assert count == 2
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("first_cue_end", "duration", "expected_text", "expected_requests"),
    [
        # Ends well inside the first 10,000 second window: one request.
        ("00:50:00.000", 3058, "One.", 1),
        # Ends at the edge of the window: the next window is read too.
        ("02:46:35.000", 10080, "One.\nTwo.", 2),
        # A long pause before the boundary does not imply completion.
        ("02:40:00.000", 10080, "One.\nTwo.", 2),
        ("02:46:35.000", 9999, "One.", 1),
    ],
)
async def test_direct_caption_download_reads_past_the_first_window(
    first_cue_end, duration, expected_text, expected_requests
):
    seen = []

    def handler(request):
        url = str(request.url)
        seen.append(url)
        assert "/segmentDuration/10000/" in url
        if url.endswith("/segmentIndex/1.vtt"):
            return httpx.Response(
                200, text=f"WEBVTT\n\n00:00:01.000 --> {first_cue_end}\nOne.\n"
            )
        if url.endswith("/segmentIndex/2.vtt"):
            return httpx.Response(
                200, text="WEBVTT\n\n02:47:00.000 --> 02:47:05.000\nTwo.\n"
            )
        raise AssertionError(f"unexpected request: {url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        vtt, fallback = await session_for(client)._fetch_vtt(
            "1_caption1", "temporary-ks", duration=duration
        )

    assert fallback is False
    assert kaltura.vtt_to_text(vtt) == expected_text
    assert len(seen) == expected_requests


async def test_gallery_pagination_keeps_the_scroller_url_query():
    """The scroller URL's own query selects the gallery; page fields are added to it."""
    first = (
        '<li class="galleryItem" aria-setsize="2">'
        '<a class="item_link" href="/media/t/1_first/678">Lecture</a></li>'
        '<script>startEndlessScroller("channelGallery", '
        '"/gallery-page?channelId=678&amp;sort=recent&amp;page=9");</script>'
    )
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "content": '<li class="galleryItem" aria-setsize="2">'
                        '<a class="item_link" href="/media/t/0_second/678">Lecture</a></li>'
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        entries, _ = await session_for(client, first).list_entries(max_entries=2)

    assert [e.entry_id for e in entries] == ["1_first", "0_second"]
    assert len(seen) == 1
    assert seen[0].path == "/gallery-page"
    assert sorted(seen[0].params.multi_items()) == [
        ("channelId", "678"),
        ("format", "ajax"),
        ("page", "2"),
        ("sort", "recent"),
    ]


def test_missing_captions_are_an_error_not_an_empty_transcript():
    with pytest.raises(kaltura.KalturaIntegrationError, match="No ready caption"):
        kaltura._choose_caption([], "en")


async def test_cancelled_launch_closes_its_temporary_client(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    monkeypatch.setenv("KALTURA_ENABLED", "true")
    monkeypatch.setenv("KALTURA_KAF_URL", "https://kaf.example.edu")
    monkeypatch.setenv("CANVAS_API_URL", "https://canvas.example.edu/api/v1")
    monkeypatch.setattr(
        kaltura,
        "make_canvas_request",
        AsyncMock(
            return_value={
                "url": "https://canvas.example.edu/launch?session_token=temporary"
            }
        ),
    )
    client = httpx.AsyncClient()
    monkeypatch.setattr(kaltura.httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(
        kaltura, "_request", AsyncMock(side_effect=asyncio.CancelledError)
    )
    with pytest.raises(asyncio.CancelledError):
        await kaltura.open_media_gallery(123, external_tool_id=45)
    assert client.is_closed


async def test_no_tool_id_never_uses_a_campus_default(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setenv("KALTURA_ENABLED", "true")
    monkeypatch.setenv("KALTURA_KAF_URL", "https://kaf.example.edu")
    monkeypatch.delenv("KALTURA_EXTERNAL_TOOL_ID", raising=False)
    monkeypatch.setenv("CANVAS_API_URL", "https://canvas.example.edu/api/v1")
    launch = AsyncMock()
    monkeypatch.setattr(kaltura, "make_canvas_request", launch)
    with pytest.raises(kaltura.KalturaIntegrationError, match="external_tool_id"):
        await kaltura.open_media_gallery(123)
    launch.assert_not_awaited()


async def test_network_error_does_not_expose_signed_url():
    def handler(request):
        raise httpx.ConnectError(
            "failed URL includes secret-playback-ks", request=request
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(kaltura.KalturaIntegrationError) as error:
            await kaltura._request(
                client,
                "GET",
                "https://kaf.example.edu/start?ks=secret-playback-ks",
                allowed_origins={"https://kaf.example.edu"},
            )
    assert "secret-playback-ks" not in str(error.value)
    assert error.value.__suppress_context__ is True


@pytest.mark.parametrize("target", ["start?launch=synthetic-launch", "play/ks/synthetic-playback"])
async def test_private_media_requests_do_not_log_session_data(target, caplog):
    import logging
    from contextvars import Context

    caplog.set_level(logging.INFO, logger="httpx")
    caplog.set_level(logging.DEBUG, logger="httpcore.http11")
    caplog.set_level(logging.DEBUG, logger="httpcore.http2")

    def handler(request):
        Context().run(logging.getLogger("httpx").info, "separate context is visible")
        for name in ("httpcore.http11", "httpcore.http2"):
            logging.getLogger(name).debug("Set-Cookie: synthetic-cookie")
        return httpx.Response(200, text="ok")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await kaltura._request(
            client, "GET", f"https://kaf.example.edu/{target}",
            allowed_origins={"https://kaf.example.edu"},
        )
    logging.getLogger("httpx").info("normal logging restored")
    assert response.text == "ok"
    assert "separate context is visible" in caplog.text
    assert "normal logging restored" in caplog.text
    assert "synthetic-" not in caplog.text


@pytest.mark.parametrize(("text", "seconds"), [
    ("50:58", 3058), ("2:48:00", 10080), ("02:40:00", 9600),
    ("00:00", None), ("3:61", None), ("1:90:30", None),
    ("00:00:10 remaining", None), (None, None),
])
def test_gallery_duration_requires_an_unambiguous_clock(text, seconds):
    assert kaltura._duration_seconds(text) == seconds


@pytest.mark.parametrize("complete", [False, True])
async def test_unknown_duration_needs_a_finished_playlist(complete):
    seen = []

    def handler(request):
        seen.append(request.url.path.split("/")[-1])
        if request.url.path.endswith("a.m3u8"):
            end = "#EXT-X-ENDLIST" if complete else ""
            return httpx.Response(200, text=f"#EXTM3U\nfirst.vtt\nsecond.vtt\n{end}")
        return httpx.Response(200, text=f"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n{seen[-1]}\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = session_for(client)
        if complete:
            body, fallback = await session._fetch_vtt("1_caption1", "temporary-ks", duration=None)
            assert fallback and kaltura.vtt_to_text(body) == "first.vtt\nsecond.vtt"
            assert seen == ["a.m3u8", "first.vtt", "second.vtt"]
        else:
            with pytest.raises(kaltura.KalturaIntegrationError, match="incomplete"):
                await session._fetch_vtt("1_caption1", "temporary-ks", duration=None)
            assert seen == ["a.m3u8"]


@pytest.mark.parametrize("quiet", [1, 2, 3])
async def test_known_duration_silent_window_preserves_every_other_cue(quiet):
    calls = []
    duration = 10010 if quiet == 2 else 20010
    count = 2 if quiet == 2 else 3
    windows = [
        "00:00:01.000 --> 02:46:30.000\nFirst.",
        "02:47:00.000 --> 02:47:05.000\nSecond.",
        "05:33:22.000 --> 05:33:24.000\nThird.",
    ]

    def handler(request):
        index = int(request.url.path.split("/")[-1].split(".")[0])
        calls.append(index)
        if index == quiet:
            return httpx.Response(200, text="WEBVTT\n")
        return httpx.Response(200, text="WEBVTT\n\n" + windows[index - 1] + "\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        vtt, fallback = await session_for(client)._fetch_vtt(
            "1_caption1", "temporary-ks", duration=duration
        )
    assert calls == list(range(1, count + 1))
    assert not fallback
    assert kaltura.vtt_to_text(vtt).splitlines() == [
        windows[i - 1].splitlines()[-1] for i in calls if i != quiet
    ]


async def test_silent_middle_window_does_not_hide_later_speech():
    seen = []

    def handler(request):
        seen.append(request.url.path.split("/")[-1])
        return httpx.Response(200, text={
            "1.vtt": "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nFirst.\n",
            "2.vtt": "WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:0\n\n",
            "3.vtt": "WEBVTT\n\n05:33:22.000 --> 05:33:24.000\nLast.\n",
        }[seen[-1]])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        vtt, _ = await session_for(client)._fetch_vtt("1_caption1", "temporary-ks", duration=20010)
    assert seen == ["1.vtt", "2.vtt", "3.vtt"]
    assert kaltura.vtt_to_text(vtt) == "First.\nLast."


async def test_entirely_silent_track_does_not_return_a_transcript():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="WEBVTT\n"))
    ) as client:
        with pytest.raises(kaltura.KalturaIntegrationError, match="no caption cues"):
            await session_for(client)._fetch_vtt("1_caption1", "temporary-ks", duration=10010)
