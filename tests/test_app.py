"""外壳冒烟测试：应用能挂载、主题生效、按键能退出。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from zhtui.app import HelpScreen, HomeScreen, ZhtuiApp
from zhtui.config import Config


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))


def test_mounts_and_quits() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config(theme="light"))
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)
            assert app.theme == "light"
            assert app.screen.query_one("#statusbar")
            await pilot.press("q")

    asyncio.run(run())


def test_help_modal_opens_and_closes() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config())
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run())


def test_renders_placeholder_copy() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config())
        async with app.run_test() as pilot:
            await pilot.pause()
            text = app.screen.query_one("#placeholder").content.plain
            assert "zhtui v" in text
            assert "B1" in text

    asyncio.run(run())
