"""列表区不要底色：ListView 默认的 $surface 与聚焦时的 5% 前景 tint 都得关掉。"""

from __future__ import annotations

import asyncio

from zhtui.app import ZhtuiApp
from zhtui.config import Config

HOME_LISTS = ("#list-feed", "#list-hot")


def test_home_lists_have_no_background() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            for selector in HOME_LISTS:
                widget = app.screen.query_one(selector)
                assert widget.styles.background.a == 0, f"{selector} 不该有底色"
                assert widget.styles.background_tint.a == 0, f"{selector} 不该有 tint"

    asyncio.run(run())


def test_home_lists_stay_transparent_when_focused() -> None:
    """聚焦后 Textual 会默认叠 5% tint，这里确认我们的 CSS 盖住了它。"""

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            view = app.screen.query_one("#list-hot")
            view.focus()
            await pilot.pause()
            assert view.has_focus
            assert view.styles.background.a == 0
            assert view.styles.background_tint.a == 0

    asyncio.run(run())
