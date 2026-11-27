"""评论页：一级评论列表、回车展开回复。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import Comment
from zhtui.config import Config
from zhtui.session import Session

PARENTS = [
    Comment(cid="c1", author="雨桐", content_html="<p>第一条评论</p>", votes=8, created=1764172800),
    Comment(cid="c2", author="路人", content_html="<p>第二条评论</p>", votes=0),
]
REPLIES = [
    Comment(cid="r1", author="作者", content_html="<p>回复内容</p>", votes=2),
]


def run_comments(monkeypatch: pytest.MonkeyPatch, actions=None, replies=None, comments=None):
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, start=0, pages=10: (
            comments if comments is not None else PARENTS,
            False,
        ),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_child_comments",
        lambda client, cid, offset=0, limit=20: (REPLIES if replies is None else replies, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题标题", "答主甲"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            if actions:
                await actions(app, pilot)
        return app

    return asyncio.run(go())


def test_comments_list(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        items = app.screen.query_one("#comments").children
        assert len(items) == 2
        first = items[0].query_one("Label").content.plain
        assert "雨桐" in first
        assert "第一条评论" in first
        assert "回车看回复" in first
        header = app.screen.query_one("#comments-header").content.plain
        assert "评论" in header and "答主甲" in header

    run_comments(monkeypatch, check)


def test_enter_expands_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        view.index = 0
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            text = view.children[0].query_one("Label").content.plain
            if "回复内容" in text:
                break
        text = view.children[0].query_one("Label").content.plain
        assert "回复内容" in text
        assert "回车收起" in text
        assert "已展开 1 条" in app.screen.query_one("#comments-status").content.plain

    run_comments(monkeypatch, check)


def test_no_replies_shows_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        view.index = 0
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            status = app.screen.query_one("#comments-status").content.plain
            if "没有回复" in status:
                break
        assert "没有回复" in app.screen.query_one("#comments-status").content.plain

    run_comments(monkeypatch, check, replies=[])


# ---- 接口解析 ----

class FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def get(self, url, params=None, headers=None):
        return self.payload


def test_comments_sorted_by_votes(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import Comment as C

    mixed = [
        C(cid="a", author="低赞", content_html="<p>1 赞</p>", votes=1),
        C(cid="b", author="高赞", content_html="<p>9 赞</p>", votes=9),
        C(cid="c", author="中赞", content_html="<p>5 赞</p>", votes=5),
    ]
    async def check(app, pilot):
        labels = [
            item.query_one("Label").content.plain
            for item in app.screen.query_one("#comments").children
        ]
        assert ["9 赞" in labels[0], "5 赞" in labels[1], "1 赞" in labels[2]] == [True, True, True]

    run_comments(monkeypatch, check, comments=mixed)


def test_fetch_comments_parses_author_member() -> None:
    from zhtui.api.endpoints import fetch_comments

    payload = {
        "data": [
            {
                "id": 123,
                "content": "<p>内容</p>",
                "vote_count": 5,
                "created_time": 1700000000,
                "author": {"member": {"name": "雨桐"}},
            }
        ],
        "paging": {"is_end": False},
    }
    comments, has_more = fetch_comments(FakeClient(payload), "aid")
    assert len(comments) == 1
    assert comments[0].cid == "123"
    assert comments[0].author == "雨桐"
    assert comments[0].votes == 5
    assert has_more is True


def test_fetch_comments_handles_empty() -> None:
    from zhtui.api.endpoints import fetch_comments

    comments, has_more = fetch_comments(FakeClient({"data": []}), "aid")
    assert comments == []
    assert has_more is False
