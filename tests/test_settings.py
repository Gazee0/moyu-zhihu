"""设置页：主题、图片、登录、登出。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.app import ZhtuiApp
from zhtui.config import Config
from zhtui.session import Session
from zhtui.ui.login import LoginScreen
from zhtui.ui.settings import SettingsScreen


def run_home(monkeypatch: pytest.MonkeyPatch, actions, session=True):
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go():
        sess = Session(cookies={"z_c0": "1"}, user={"name": "小明"}) if session else None
        app = ZhtuiApp(config=Config(), session=sess)
        async with app.run_test(size=(80, 30)) as pilot:
            await pilot.pause()
            await pilot.press("s")
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if isinstance(app.screen, SettingsScreen):
                    break
            await actions(app, pilot)
        return app

    return asyncio.run(go())


def test_settings_opens_from_home(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        assert isinstance(app.screen, SettingsScreen)
        labels = [
            c.query_one("Label").content.plain
            for c in app.screen.query_one("#settings").children
        ]
        joined = "\n".join(labels)
        assert "主题" in joined
        assert "图片" in joined
        assert "登录" in joined
        assert "登出" in joined

    run_home(monkeypatch, check)


def test_toggle_theme_and_image(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#settings")
        view.index = 0
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert app.theme == "light"
        assert app.config.theme == "light"
        assert Config.load().theme == "light"

        view.index = 1
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert app.config.image_mode == "none"

    run_home(monkeypatch, check)


def test_login_row_opens_login(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#settings")
        view.index = 2
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if isinstance(app.screen, LoginScreen):
                break
        assert isinstance(app.screen, LoginScreen)

    run_home(monkeypatch, check)


def test_logout_clears_session(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#settings")
        view.index = 3
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if not isinstance(app.screen, SettingsScreen):
                break
        assert app.session is None
        from zhtui.ui.home import HomeScreen

        assert isinstance(app.screen, HomeScreen)
        assert "未登录" in app.screen.query_one("#who").content.plain

    run_home(monkeypatch, check)


def test_escape_returns_from_pushed_login(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        app.screen.query_one("#settings").index = 2
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if isinstance(app.screen, LoginScreen):
                break
        assert isinstance(app.screen, LoginScreen)
        await pilot.press("escape")
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if isinstance(app.screen, SettingsScreen):
                break
        assert isinstance(app.screen, SettingsScreen)

    run_home(monkeypatch, check)


def test_settings_status_shows_position(monkeypatch: pytest.MonkeyPatch) -> None:
    """设置页状态栏显示「当前第几项/总项数」。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.settings import SettingsScreen

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test(size=(90, 24)) as pilot:
            app.push_screen(SettingsScreen())
            for _ in range(30):
                await pilot.pause()
                await asyncio.sleep(0.02)
            status = app.screen.query_one("#statusbar").content.plain
            assert status.startswith("1/4"), status

            view = app.screen.query_one("#settings")
            view.index = 2
            for _ in range(30):
                await pilot.pause()
                await asyncio.sleep(0.02)
                status = app.screen.query_one("#statusbar").content.plain
                if status.startswith("3/4"):
                    break
            assert status.startswith("3/4"), status

    asyncio.run(go())
