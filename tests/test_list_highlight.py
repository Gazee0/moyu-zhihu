"""列表高亮：同一时刻只能有一个选中条。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import FeedItem, HotItem
from zhtui.app import ZhtuiApp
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
    for i in range(1, 7)
]
HOT = [HotItem(qid=str(i), title=f"热榜问题{i}", heat=f"{i} 万热度") for i in range(1, 7)]


async def settle(pilot, rounds: int = 6) -> None:
    """让 10ms 的回填定时器有机会跑完。"""
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.015)


def run_home(monkeypatch: pytest.MonkeyPatch, body) -> None:
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: list(HOT))
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (list(FEED), None)
    )

    async def go() -> None:
        app = ZhtuiApp(
            config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "测试"})
        )
        async with app.run_test(size=(100, 40)) as pilot:
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await settle(pilot)
            await body(app, pilot)

    asyncio.run(go())


def highlighted(view) -> list[int]:
    """既有高亮类、又处于 highlighted 状态的下标。"""
    return [
        index
        for index, child in enumerate(view.children)
        if child.highlighted and "-highlight" in child.classes
    ]


def orphan_classes(view) -> list[int]:
    """只剩个 class、状态不是 highlighted 的残影 —— 就是"两条竖线"的来源。"""
    return [
        index
        for index, child in enumerate(view.children)
        if "-highlight" in child.classes and not child.highlighted
    ]


def test_rebuild_keeps_single_highlight(monkeypatch: pytest.MonkeyPatch) -> None:
    """重排列表（清空再填）后，选中条要精确落在记录的位置，且只有一个。"""

    async def body(app, pilot) -> None:
        screen = app.screen
        view = screen.query_one("#list-feed")

        screen.fill_rows("feed", select=2)
        await settle(pilot)

        assert view.index == 2
        assert highlighted(view) == [2]
        assert orphan_classes(view) == []

    run_home(monkeypatch, body)


def test_switching_tabs_leaves_single_highlight(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个列表来回切换，各自只保留一条选中，不留残影。"""

    async def body(app, pilot) -> None:
        screen = app.screen
        feed_view = screen.query_one("#list-feed")
        hot_view = screen.query_one("#list-hot")

        feed_view.index = 2
        await settle(pilot)

        await pilot.press("2")
        await settle(pilot)
        assert highlighted(hot_view) == [0]
        assert orphan_classes(hot_view) == []
        assert orphan_classes(feed_view) == []

        await pilot.press("1")
        await settle(pilot)
        assert highlighted(feed_view) == [2]
        assert orphan_classes(feed_view) == []

    run_home(monkeypatch, body)


def test_moving_selection_leaves_no_trail(monkeypatch: pytest.MonkeyPatch) -> None:
    """连续移动选中，只应有当前这一条亮着。"""

    async def body(app, pilot) -> None:
        view = app.screen.query_one("#list-feed")

        for expected in (1, 2, 3):
            await pilot.press("down")
            await settle(pilot, 6)
            assert highlighted(view) == [expected]
            assert orphan_classes(view) == []

    run_home(monkeypatch, body)
