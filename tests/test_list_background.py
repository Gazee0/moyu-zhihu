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

def test_app_and_screen_are_transparent() -> None:
    """整块界面不铺底色，交给终端自己的背景。"""

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.styles.background.a == 0, "App 不该铺底色"
            assert app.screen.styles.background.a == 0, "Screen 不该铺底色"

    asyncio.run(run())


def test_bars_have_no_background() -> None:
    """顶部标签栏、状态栏、底部键位栏都透明。"""

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            for selector in ("#tabbar", "#statusbar"):
                assert app.screen.query_one(selector).styles.background.a == 0, selector
            from zhtui.ui.shortcuts import ShortcutBar

            assert app.screen.query_one(ShortcutBar).styles.background.a == 0

    asyncio.run(run())
