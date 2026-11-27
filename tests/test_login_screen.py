"""登录页：Cookie 粘贴、浏览器读取。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.config import Config
from zhtui.session import load_session


class FakeClient:
    def __init__(self, cookies, **kwargs) -> None:
        self.cookies = dict(cookies)

    def fill_missing_cookies(self) -> None:
        pass

    def me(self) -> dict:
        return {"name": "测试用户", "id": "u1"}

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def fast(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("zhtui.session.CLI_COOKIE_FILE", tmp_path / "no-cli.json")
    monkeypatch.setattr("zhtui.ui.login.Client", FakeClient)


def run_app(condition, timeout: float = 4.0):
    from zhtui.app import ZhtuiApp

    async def go():
        app = ZhtuiApp(config=Config(), session=None)
        snap: dict = {"ok": False}
        async with app.run_test() as pilot:
            deadline = time.time() + timeout
            while time.time() < deadline:
                await pilot.pause()
                await asyncio.sleep(0.02)
                if condition(app):
                    snap["ok"] = True
                    break
            snap["screen"] = type(app.screen).__name__
            for selector in ("#login-status", "#login-hint"):
                try:
                    snap[selector] = app.screen.query_one(selector).content.plain
                except Exception:
                    pass
        return app, snap

    return asyncio.run(go())


def test_login_screen_offers_browser_and_cookie() -> None:
    app, snap = run_app(lambda a: "#login-status" in snap_or_empty(a))
    assert snap["screen"] == "LoginScreen"
    assert "b" in snap["#login-hint"]
    assert "Cookie" in snap["#login-hint"]


def snap_or_empty(app) -> dict:
    try:
        return {"#login-status": app.screen.query_one("#login-status").content.plain}
    except Exception:
        return {}


def test_cookie_modal_rejects_missing_z_c0() -> None:
    from textual.widgets import Input

    from zhtui.app import ZhtuiApp
    from zhtui.ui.login import CookieModal

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            modal = app.screen
            assert isinstance(modal, CookieModal)
            modal.on_input_submitted(Input.Submitted(modal.query_one("#cookie-input"), "bad=1"))
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if modal.query_one("#dialog-error").content.plain:
                    break
            assert "z_c0" in modal.query_one("#dialog-error").content.plain

    asyncio.run(run())


def test_cookie_modal_logs_in_with_valid_cookie() -> None:
    from textual.widgets import Input

    from zhtui.app import ZhtuiApp
    from zhtui.ui.login import CookieModal

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            modal = app.screen
            assert isinstance(modal, CookieModal)
            modal.on_input_submitted(
                Input.Submitted(modal.query_one("#cookie-input"), "z_c0=abc; _xsrf=x; d_c0=d")
            )
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.session is not None:
                    break
            assert app.session is not None
            assert type(app.screen).__name__ == "HomeScreen"

    asyncio.run(run())


def test_browser_login_reads_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """b 从浏览器读取登录态，成功后进主屏。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.home import HomeScreen

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    monkeypatch.setattr(
        "zhtui.ui.login.import_from_browsers",
        lambda: ({"z_c0": "abc", "_xsrf": "x"}, "Chrome"),
    )

    async def run() -> ZhtuiApp:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("b")
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if isinstance(app.screen, HomeScreen):
                    break
            assert isinstance(app.screen, HomeScreen)
            assert app.session is not None
            assert app.session.cookies.get("z_c0") == "abc"
        return app

    asyncio.run(run())
