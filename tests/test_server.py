"""Tool behaviour with a mocked Blackboard HTTP layer (no network, no session)."""
import asyncio
import tempfile
from pathlib import Path

import httpx
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from bb import server
from bb.blackboard import Blackboard

C = "/learn/api/public/v1/courses/_1_1/contents"


def use(routes: dict) -> None:
    """Make the tools talk to a fake Blackboard: {path: (status, json)}."""
    def handler(request: httpx.Request) -> httpx.Response:
        status, body = routes.get(request.url.path, (404, {"status": 404, "message": "Cannot find the resource requested"}))
        return httpx.Response(status, json=body)

    fake = Blackboard.__new__(Blackboard)
    fake.http = httpx.Client(base_url="https://bb.test", transport=httpx.MockTransport(handler))
    fake._me = "_me_1"
    server._bb = fake


def test_folder_id_that_is_not_a_folder_returns_the_item_itself():
    use({
        f"{C}/_9_1/children": (400, {"status": 400, "message": "The content with id of _9_1 is not a folder or learning unit."}),
        f"{C}/_9_1": (200, {"id": "_9_1", "title": "Essay", "body": "<p>" + "word " * 300 + "</p>",
                            "contentHandler": {"id": "resource/x-bb-assignment"}}),
    })
    (item,) = server.get_course_content("_1_1", "_9_1")
    assert item["id"] == "_9_1" and item["type"] == "resource/x-bb-assignment"
    assert len(item["text"]) > 500 and item["text"].startswith("word word")


def test_folder_listing_still_works():
    use({f"{C}/_9_1/children": (200, {"results": [{"id": "_10_1", "title": "Slides"}]})})
    assert [i["id"] for i in server.get_course_content("_1_1", "_9_1")] == ["_10_1"]


def test_download_from_item_without_attachment_support_is_empty_with_note():
    use({
        "/learn/api/public/v1/users/_me_1/courses": (200, {"results": []}),
        f"{C}/_9_1/attachments": (400, {"status": 400, "message": "The Content Item does not support file attachments"}),
    })
    server.DOWNLOAD_DIR = Path(tempfile.mkdtemp())
    out = server.download_course_files("_1_1", "_9_1")
    assert out["files"] == [] and out["note"]
    assert not list(server.DOWNLOAD_DIR.iterdir())


def test_blackboard_error_text_reaches_the_mcp_client():
    use({})
    try:
        asyncio.run(server.mcp.call_tool("get_course_content", {"course_id": "_404_1"}))
    except ToolError as e:
        assert not isinstance(e, UnexpectedToolError)  # that one hides the message
        assert "404" in str(e) and "Cannot find the resource requested" in str(e)
    else:
        raise AssertionError("expected a ToolError")


def test_no_private_helper_is_exposed_as_a_tool():
    names = [t.name for t in asyncio.run(server.mcp.list_tools())]
    assert "get_course_content" in names and not [n for n in names if n.startswith("_")]


def test_deadline_windows_stay_under_the_16_week_cap_across_a_dst_change():
    from datetime import datetime, timedelta, timezone

    spans = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        spans.append(datetime.fromisoformat(q["until"]) - datetime.fromisoformat(q["since"]))
        return httpx.Response(200, json={"results": []})

    use({})
    server._bb.http = httpx.Client(base_url="https://bb.test", transport=httpx.MockTransport(handler))
    start = datetime(2026, 12, 14, tzinfo=timezone.utc)
    server._bb.deadlines(start, start + timedelta(days=180))
    # Blackboard measures the span in local time: 16 weeks + the DST hour is refused.
    assert sum(spans, timedelta()) == timedelta(days=180)
    assert max(spans) <= timedelta(weeks=16) - timedelta(hours=1)
