"""401 的处理：先复核再决定，别让一次风控把登录态删掉。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.client import ApiError, AuthError
from zhtui.config import Config
from zhtui.session import load_session, logout_marker, save_session, session_file

COOKIES = {"z_c0": "c0-value", "_xsrf": "x", "d_c0": "d"}
CALLS = {"me": 0}


class OkClient:
    """复核通过：cookie 仍然有效。"""

    def __init__(self, cookies=None, **_kwargs) -> None:
        self.cookies = dict(cookies or {})

    def fill_missing_cookies(self) -> None:
        pass

    def me(self) -> dict:
        CALLS["me"] += 1
        return {"name": "小明", "id": "u1"}

    def get(self, *_args, **_kwargs):
        return {}

    def close(self) -> None:
        pass


class DeadClient(OkClient):
    def me(self) -> dict:
        CALLS["me"] += 1
        raise AuthError("登录已失效", status=401)


class FlakyClient(OkClient):
    def me(self) -> dict:
        CALLS["me"] += 1
        raise ApiError("网络请求失败：连接超时")


def isolate(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )


def require_login_once(monkeypatch: pytest.MonkeyPatch, client_cls):
    """触发一次 401 处理，等复核跑完，返回 app。"""
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", client_cls)
    save_session(COOKIES, {"name": "小明"})

    async def go():
        app = ZhtuiApp(config=Config(), session=load_session())
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            CALLS["me"] = 0
            app.require_login()
            # 复核是 worker 线程 + call_from_thread 回来的，等它跑完即可
            for _ in range(100):
                await pilot.pause()
                await asyncio.sleep(0.01)
                if CALLS["me"]:
                    break
            for _ in range(5):
                await pilot.pause()
                await asyncio.sleep(0.02)
        return app

    return asyncio.run(go())


def test_recheck_passes_keeps_session(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """401 但 /me 复核通过（风控/限流）→ 登录态必须留住。"""
    isolate(monkeypatch, tmp_path)
    app = require_login_once(monkeypatch, OkClient)

    assert session_file().exists(), "session.json 不该被删"
    assert not logout_marker().exists(), "不该写登出标记"
    assert app.session is not None
    assert app.session.cookies.get("z_c0") == "c0-value"


def test_recheck_fails_logs_out(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """/me 也 401：确实失效，才清掉登录态。"""
    isolate(monkeypatch, tmp_path)
    app = require_login_once(monkeypatch, DeadClient)

    assert not session_file().exists()
    assert logout_marker().exists()
    assert app.session is None


def test_recheck_network_error_keeps_session(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """复核时断网：保守处理，登录态留着。"""
    isolate(monkeypatch, tmp_path)
    app = require_login_once(monkeypatch, FlakyClient)

    assert session_file().exists()
    assert app.session is not None
