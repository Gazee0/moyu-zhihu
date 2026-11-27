"""登录页：扫码成功、风控提示、开始失败、过期。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.auth.qrcode_flow import Challenge, LoginState, PollResult, QrLoginError
from zhtui.config import Config
from zhtui.session import load_session


class FakeFlow:
    """可控的扫码流程：按脚本依次返回状态。"""

    script: list[PollResult] = []
    begin_error: str | None = None
    instances: list["FakeFlow"] = []

    def __init__(self, *args, **kwargs) -> None:
        self.closed = False
        self.step = 0
        FakeFlow.instances.append(self)

    def begin(self) -> Challenge:
        if FakeFlow.begin_error:
            raise QrLoginError(FakeFlow.begin_error)
        return Challenge(token="tok", link="https://www.zhihu.com/account/scan/login/abc", expires_at=0)

    def check(self, challenge: Challenge) -> PollResult:
        if self.step < len(FakeFlow.script):
            result = FakeFlow.script[self.step]
            self.step += 1
            return result
        return PollResult(LoginState.WAITING, "等待扫码")

    def close(self) -> None:
        self.closed = True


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
    monkeypatch.setattr("zhtui.ui.login.QrLogin", FakeFlow)
    monkeypatch.setattr("zhtui.ui.login.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.login.POLL_INTERVAL", 0.01)
    FakeFlow.script = []
    FakeFlow.begin_error = None
    FakeFlow.instances = []


def run_app(condition, timeout: float = 4.0):
    """跑应用直到 condition(app) 成立或超时，返回 (app, 界面快照)。"""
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


def status_text(app) -> str:
    try:
        return app.screen.query_one("#login-status").content.plain
    except Exception:
        return ""


def test_login_attempts_qr_creation() -> None:
    app, snap = run_app(lambda a: bool(FakeFlow.instances))
    assert snap["ok"]
    assert snap["screen"] == "LoginScreen"


def test_successful_scan_switches_to_home_and_saves() -> None:
    FakeFlow.script = [
        PollResult(LoginState.WAITING, "等待扫码"),
        PollResult(LoginState.SCANNED, "已扫码，请在手机上点「确认登录」"),
        PollResult(
            LoginState.CONFIRMED,
            "登录成功",
            {"z_c0": "zc0-value", "_xsrf": "x", "d_c0": "d"},
        ),
    ]
    app, snap = run_app(lambda a: a.session is not None)
    assert snap["ok"]
    assert app.session is not None and app.session.name == "测试用户"
    assert snap["screen"] == "HomeScreen"
    assert load_session() is not None


def test_risk_control_shows_hint() -> None:
    FakeFlow.script = [
        PollResult(LoginState.RISK, "知乎要求人机验证（网络环境异常），扫码登录暂不可用")
    ]
    app, snap = run_app(lambda a: "人机验证" in status_text(a))
    assert snap["ok"]
    assert "人机验证" in snap["#login-status"]
    assert "Cookie" in snap["#login-hint"]


def test_begin_failure_shows_retry_hint() -> None:
    FakeFlow.begin_error = "无法连接知乎，请检查网络"
    app, snap = run_app(lambda a: "无法连接" in status_text(a))
    assert snap["ok"]
    assert "重试" in snap["#login-hint"]


def test_expired_shows_regenerate_hint() -> None:
    FakeFlow.script = [PollResult(LoginState.EXPIRED, "二维码已过期")]
    app, snap = run_app(lambda a: "r" in a.screen.query_one("#login-hint").content.plain)
    assert snap["ok"]
    assert "过期" in snap["#login-status"]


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
