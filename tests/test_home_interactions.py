"""首页交互：o 用浏览器打开、点标签切换、序号右对齐。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import FeedItem, HotItem
from zhtui.config import Config
from zhtui.session import Session

FEED = [
    FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": i,
                "excerpt": "摘要",
                "content": "<p>正文</p>",
                "author": {"name": f"作者{i}"},
                "question": {"id": i, "title": f"推荐问题{i}"},
            }
        }
    )
    for i in range(1, 4)
]
HOT = [HotItem(qid=str(i), title=f"热榜问题{i}", heat=f"{i} 万热度") for i in range(1, 16)]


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
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: HOT)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (FEED, None)
    )
    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


async def settle(pilot, rounds: int = 30) -> None:
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.02)


def test_o_opens_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        opened: list[str] = []
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            app.open_url = opened.append  # type: ignore[method-assign]
            await pilot.press("o")
            await settle(pilot, 5)
            assert opened, "o 应该用浏览器打开当前条目"
            assert "zhihu.com/question/1" in opened[0]

    asyncio.run(go())


def test_click_tab_switches_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            screen = app.screen
            assert screen.mode == "feed"
            # 点「2 热榜」的位置（「 1 推荐 」占 8 格，再接 3 格空隙）
            await pilot.click("#tabs", offset=(12, 0))
            await settle(pilot, 40)
            assert app.screen.mode == "hot", "点标签应该切到热榜"

    asyncio.run(go())


def test_index_numbers_are_right_aligned(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 40)) as pilot:
            await settle(pilot)
            await pilot.press("2")
            await settle(pilot, 60)
            view = app.screen.query_one("#list-hot")
            labels = [child.query_one("Label").content.plain.splitlines()[0] for child in view.children]
            assert len(labels) >= 10, labels
            # 9 和 10 的行首应该对齐（都是两位宽度）
            assert labels[8].startswith(" 9 "), labels[8]
            assert labels[9].startswith("10 "), labels[9]

    asyncio.run(go())


def test_feed_index_is_left_aligned(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐列表的序号左对齐（两位数不补前导空格）。"""
    from zhtui.app import ZhtuiApp

    items = [
        FeedItem.from_raw(
            {
                "target": {
                    "type": "answer",
                    "id": i,
                    "excerpt": "摘要",
                    "content": "<p>正文</p>",
                    "author": {"name": f"作者{i}"},
                    "question": {"id": i, "title": f"问题{i}"},
                }
            }
        )
        for i in range(1, 13)
    ]
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (items, None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 60)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 12:
                    break
            await pilot.pause()
            labels = [child.query_one("Label").content.plain.splitlines()[0] for child in view.children]
            assert labels[0].startswith("1 "), labels[0]
            assert labels[11].startswith("12 "), labels[11]

    asyncio.run(go())


def test_c_opens_comments_from_hot_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """首页按 c 看当前条目的评论（热榜 = 问题的评论）。"""
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([], None, 0),
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("2")
            await settle(pilot, 60)
            await pilot.press("c")
            await settle(pilot, 40)
            assert isinstance(app.screen, CommentsScreen), type(app.screen).__name__
            assert app.screen.kind == "question"
            assert app.screen.aid == HOT[0].qid

    asyncio.run(go())


def test_c_opens_comments_from_feed_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """首页推荐卡片按 c 看回答的评论。"""
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([], None, 0),
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("c")
            await settle(pilot, 40)
            assert isinstance(app.screen, CommentsScreen), type(app.screen).__name__
            assert app.screen.kind == "answer"
            assert app.screen.aid == "1"

    asyncio.run(go())
