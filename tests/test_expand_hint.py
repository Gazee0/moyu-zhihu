"""展开提示：可展开的地方在标题/数据行末尾显示 ▸ / ▾。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Answer, Author, Comment, FeedItem, Question
from zhtui.config import Config
from zhtui.session import Session


class FakeClient:
    cookies = {"z_c0": "1"}

    def __init__(self, cookies=None, **_kwargs) -> None:
        self.cookies = dict(cookies or {})

    def fill_missing_cookies(self) -> None:
        pass

    def get(self, *_args, **_kwargs):
        return {}

    def close(self) -> None:
        pass


def make_app(monkeypatch: pytest.MonkeyPatch):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


async def settle(pilot, rounds: int = 30) -> None:
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.02)


def test_reader_answer_shows_expand_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.reader import ReaderScreen

    question = Question(qid="1", title="问题", answer_count=1)
    answers = [Answer(aid="a1", qid="1", author=Author(name="答主"), content_html="<p>正文</p>", votes=5)]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, offset=0, limit=10: (question, answers, False),
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("1", "问题"))
            await settle(pilot)
            label = app.screen.query_one("#answers").children[0].query_one("Label")
            assert "▸" in label.content.plain.splitlines()[0]
            await pilot.press("space")
            await settle(pilot)
            assert "▾" in label.content.plain.splitlines()[0]

    asyncio.run(go())


def test_comments_show_expand_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.comments import CommentsScreen

    comments = [Comment(cid="c1", author="甲", content_html="<p>评论</p>", votes=2, child_count=2)]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (comments, None, 1),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_child_comments",
        lambda client, cid, limit=20, cursor=None: (
            [Comment(cid="r1", author="乙", content_html="<p>回复</p>")],
            None,
            1,
        ),
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            await settle(pilot)
            label = app.screen.query_one("#comments").children[0].query_one("Label")
            assert "2 条回复  ▸" in label.content.plain
            await pilot.press("space")
            await settle(pilot)
            assert "2 条回复  ▾" in label.content.plain

    asyncio.run(go())


def test_feed_card_shows_expand_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import HotItem

    item = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 1,
                "excerpt": "摘要",
                "content": "<p>完整正文</p>",
                "author": {"name": "作者"},
                "question": {"id": 1, "title": "推荐问题"},
            }
        }
    )
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            label = app.screen.query_one("#list-feed").children[0].query_one("Label")
            lines = label.content.plain.splitlines()
            assert any("▸" in line for line in lines), lines

    asyncio.run(go())
