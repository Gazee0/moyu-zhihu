"""登录页：Cookie 粘贴、浏览器读取（从设置进入）。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.config import Config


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
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )


def run_guest(actions, timeout: float = 4.0):
    """以游客身份启动，执行 actions(app, pilot)。"""
    from zhtui.app import ZhtuiApp

    async def go():
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            deadline = time.time() + timeout
            while time.time() < deadline:
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query("#who"):
                    break
            await actions(app, pilot)
        return app

    return asyncio.run(go())


async def open_login(app, pilot) -> None:
    """设置 → 登录。"""
    from zhtui.ui.login import LoginScreen
    from zhtui.ui.settings import SettingsScreen

    await pilot.press("s")
    for _ in range(40):
        await pilot.pause()
        await asyncio.sleep(0.02)
        if isinstance(app.screen, SettingsScreen):
            break
    app.screen.query_one("#settings").index = 2
    await pilot.pause()
    await pilot.press("enter")
    for _ in range(40):
        await pilot.pause()
        await asyncio.sleep(0.02)
        if isinstance(app.screen, LoginScreen):
            break


async def choose(app, pilot, index: int) -> None:
    """在登录方式列表里选中第 index 项并回车。"""
    view = app.screen.query_one("#login-methods")
    view.index = index
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


def test_login_screen_offers_browser_and_cookie() -> None:
    async def check(app, pilot):
        await open_login(app, pilot)
        from zhtui.ui.login import LoginScreen

        assert isinstance(app.screen, LoginScreen)
        labels = [
            item.query_one("Label").content.plain
            for item in app.screen.query_one("#login-methods").children
        ]
        joined = "\n".join(labels)
        assert "窗口登录" in joined and "浏览器读取" in joined and "Cookie" in joined
        hint = app.screen.query_one("#login-hint").content.plain
        assert "Enter" in hint and "↑↓" in hint

    run_guest(check)


def test_cookie_modal_rejects_missing_z_c0() -> None:
    from textual.widgets import Input

    from zhtui.ui.login import CookieModal

    async def check(app, pilot):
        await open_login(app, pilot)
        await choose(app, pilot, 2)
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

    run_guest(check)


def test_cookie_modal_logs_in_with_valid_cookie() -> None:
    from textual.widgets import Input

    from zhtui.ui.login import CookieModal

    async def check(app, pilot):
        await open_login(app, pilot)
        await choose(app, pilot, 2)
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

    run_guest(check)


def test_browser_login_reads_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """列表里选「浏览器读取」，成功后进主屏。"""
    from zhtui.auth.browser_cookies import BrowserReport
    from zhtui.ui.home import HomeScreen

    def fake_report():
        return BrowserReport(
            cookies={"z_c0": "abc", "_xsrf": "x"},
            source="Chrome",
            found=["Chrome (Default)"],
            has_session=True,
        )

    monkeypatch.setattr("zhtui.ui.login.import_browser_cookies", fake_report)

    async def check(app, pilot):
        await open_login(app, pilot)
        await choose(app, pilot, 1)
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if isinstance(app.screen, HomeScreen):
                break
        assert isinstance(app.screen, HomeScreen)
        assert app.session is not None
        assert app.session.cookies.get("z_c0") == "abc"

    run_guest(check)


def test_window_login_reads_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """列表里选「窗口登录」，拿到 cookie 后进主屏。"""
    from zhtui.auth.browser_window import WindowLogin
    from zhtui.ui.home import HomeScreen

    seen: dict = {}

    def fake_capture(*, profile_dir, timeout=300.0, status=None, should_stop=None):
        seen["profile_dir"] = profile_dir
        if status:
            status("正在打开 Chrome 登录窗口…")
        return WindowLogin(cookies={"z_c0": "from-window", "_xsrf": "x"}, browser="Chrome")

    monkeypatch.setattr("zhtui.ui.login.capture_cookies_via_window", fake_capture)

    async def check(app, pilot):
        await open_login(app, pilot)
        await choose(app, pilot, 0)
        for _ in range(120):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if isinstance(app.screen, HomeScreen):
                break
        assert isinstance(app.screen, HomeScreen)
        assert app.session is not None
        assert app.session.cookies.get("z_c0") == "from-window"
        assert str(seen["profile_dir"]).endswith("browser-profile")

    run_guest(check)


def test_window_login_cancelled_stays_on_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """窗口登录没拿到 cookie 时留在登录页并提示，不崩。"""
    from zhtui.ui.login import LoginScreen

    monkeypatch.setattr("zhtui.ui.login.capture_cookies_via_window", lambda **kwargs: None)

    async def check(app, pilot):
        await open_login(app, pilot)
        await choose(app, pilot, 0)
        for _ in range(120):
            await pilot.pause()
            await asyncio.sleep(0.02)
            status = app.screen.query_one("#login-status").content.plain
            if "没有完成" in status:
                break
        assert isinstance(app.screen, LoginScreen)
        assert "没有完成" in app.screen.query_one("#login-status").content.plain
        assert app.session is None

    run_guest(check)
