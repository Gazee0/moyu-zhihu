"""主屏布局：热榜左右两列各占一半。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import HotItem
from zhtui.app import ZhtuiApp
from zhtui.config import Config
from zhtui.session import Session

HOT = [HotItem(qid=str(i), title=f"热榜问题 {i}", heat=f"{i}000 万热度") for i in range(1, 6)]


def check_split(monkeypatch: pytest.MonkeyPatch, size: tuple[int, int], half: int) -> None:
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: list(HOT))

    async def go() -> None:
        app = ZhtuiApp(
            config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "测试"})
        )
        async with app.run_test(size=size) as pilot:
            await pilot.press("2")  # 切到热榜
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-hot").children:
                    break
            await pilot.pause()

            view = app.screen.query_one("#list-hot")
            preview = app.screen.query_one("#preview")
            assert view.region.width == half, "左列应占一半"
            assert preview.region.width == half, "右列应占一半（1 格分隔线算在右列里）"
            assert preview.region.x == half, "分隔线应落在正中"

    asyncio.run(go())


def test_hot_columns_share_width_evenly(monkeypatch: pytest.MonkeyPatch) -> None:
    check_split(monkeypatch, (100, 30), 50)


def test_narrow_screen_keeps_even_split(monkeypatch: pytest.MonkeyPatch) -> None:
    check_split(monkeypatch, (80, 24), 40)
