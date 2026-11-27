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


def test_imported_session_fills_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """导入的登录态没有昵称，启动后应异步补上。"""
    from zhtui.session import Session

    monkeypatch.setattr("zhtui.api.client.Client.me", lambda self: {"name": "导入用户"})
    monkeypatch.setattr("zhtui.api.client.Client.fill_missing_cookies", lambda self: None)

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "zc0"}))
        async with app.run_test() as pilot:
            for _ in range(50):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.session and app.session.user:
                    break
            assert app.session is not None
            assert app.session.user.get("name") == "导入用户"
            who = app.screen.query_one("#who").content.plain
            assert "导入用户" in who

    asyncio.run(run())
