"""关注流：第三个标签页。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Moment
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


MOMENTS = [
    Moment(
        moment_id="m1",
        action="弗兰克扬赞同了回答",
        created=1700000000,
        kind="answer",
        item_id="11",
        qid="1",
        title="豆包工作在哪些场景下特别好用？",
        author="壹哥",
        excerpt="对我来说，肯定是答话类的工作了。",
        votes=2,
        comments=0,
    ),
    Moment(
        moment_id="m2",
        action="经济观察报发表了文章",
        created=1700000000,
        kind="article",
        item_id="22",
        title="MG 宣布 2027 年起停产燃油车",
        author="经济观察报",
        excerpt="记者获悉，上汽 MG 在广州车展上宣布。",
        votes=0,
        comments=0,
    ),
]


def make_app(monkeypatch: pytest.MonkeyPatch, moments=None):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_moments",
        lambda client, next_url=None, limit=10: (MOMENTS if moments is None else moments, None),
    )
    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


async def settle(pilot, rounds: int = 60) -> None:
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.02)


def test_follow_tab_shows_moments(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("1")
            await settle(pilot)
            view = app.screen.query_one("#list-follow")
            labels = [child.query_one("Label").content.plain for child in view.children]
            assert len(labels) == 2, labels
            assert "弗兰克扬赞同了回答" in labels[0]
            assert "豆包工作在哪些场景下特别好用？" in labels[0]
            assert "经济观察报发表了文章" in labels[1]
            status = app.screen.query_one("#statusbar").content.plain
            assert "关注 2 条" in status, status
            # 关注流也能 space 展开/收起
            from zhtui.ui.shortcuts import ShortcutBar

            assert "space" in app.screen.query_one(ShortcutBar).keys

    asyncio.run(go())


def test_follow_enter_opens_reader_or_article(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.article import ArticleScreen
    from zhtui.ui.reader import ReaderScreen

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("1")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            assert isinstance(app.screen, (ReaderScreen, ArticleScreen)), type(app.screen).__name__

    asyncio.run(go())


def test_back_to_feed_from_follow(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("1")
            await settle(pilot)
            assert app.screen.mode == "follow"
            await pilot.press("2")
            await settle(pilot)
            assert app.screen.mode == "feed"

    asyncio.run(go())


def test_follow_space_expands_card(monkeypatch: pytest.MonkeyPatch) -> None:
    """关注流也能用 space 展开/收起全文。"""
    moment = Moment(
        moment_id="m1",
        action="某人赞同了回答",
        created=1700000000,
        kind="answer",
        item_id="11",
        qid="1",
        title="问题标题",
        author="作者",
        excerpt="摘要",
        votes=1,
        content_html="<p>这是展开后的完整正文。</p>",
    )

    async def go() -> None:
        app = make_app(monkeypatch, moments=[moment])
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("1")
            await settle(pilot)
            view = app.screen.query_one("#list-follow")
            await pilot.press("space")
            await settle(pilot)
            text = view.children[0].query_one("Label").content.plain
            assert "这是展开后的完整正文" in text and "▾" in text, text
            await pilot.press("space")
            await settle(pilot)
            text = view.children[0].query_one("Label").content.plain
            assert "▸" in text and "▾" not in text, text

    asyncio.run(go())


def test_click_follow_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    """点「1 关注」也要能切过去。"""
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.click("#tabs", offset=(2, 0))
            await settle(pilot)
            assert app.screen.mode == "follow", app.screen.mode

    asyncio.run(go())
