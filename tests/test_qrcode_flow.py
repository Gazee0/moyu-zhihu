"""扫码状态机：用假 session 覆盖各种返回。"""

from __future__ import annotations

import json

import pytest
from requests.cookies import RequestsCookieJar

from zhtui.auth.qrcode_flow import (
    Challenge,
    LoginState,
    QrLogin,
    QrLoginError,
)


class FakeResponse:
    def __init__(self, status: int = 200, payload=None, text: str = "") -> None:
        self.status_code = status
        self._payload = payload
        if text:
            self.text = text
        elif payload is not None:
            self.text = json.dumps(payload)
        else:
            self.text = ""

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """按 (method, url 片段) 匹配返回，够用即可。"""

    def __init__(self, routes: dict[tuple[str, str], FakeResponse]) -> None:
        self.routes = routes
        self.headers: dict[str, str] = {}
        self.cookies = RequestsCookieJar()
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url))
        for (m, fragment), resp in self.routes.items():
            if m == method and fragment in url:
                return resp
        return FakeResponse(404, None, "")

    def get(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)

    def close(self) -> None:
        pass


def make_begin_session(qr_response: FakeResponse) -> FakeSession:
    return FakeSession(
        {
            ("GET", "/signin"): FakeResponse(200, None, "<html></html>"),
            ("POST", "/udid"): FakeResponse(200, {}),
            ("GET", "captcha"): FakeResponse(200, {}),
            ("POST", "/login/qrcode"): qr_response,
        }
    )


def test_begin_returns_challenge() -> None:
    resp = FakeResponse(
        200,
        {
            "token": "tok-123",
            "link": "https://www.zhihu.com/account/scan/login/abc?/api/login/qrcode",
            "expires_at": 1700000000,
        },
    )
    session = make_begin_session(resp)
    session.cookies.set("_xsrf", "xsrf-value", domain=".zhihu.com")
    flow = QrLogin(session)

    challenge = flow.begin()

    assert challenge.token == "tok-123"
    assert challenge.link.startswith("https://www.zhihu.com/account/scan/login/")
    assert challenge.expires_at == 1700000000
    assert session.headers["x-xsrftoken"] == "xsrf-value"


def test_begin_raises_on_risk_control() -> None:
    body = '{"error":{"code":40352,"message":"系统监测到您的网络环境存在异常"}}'
    session = make_begin_session(FakeResponse(403, None, body))
    with pytest.raises(QrLoginError, match="人机验证"):
        QrLogin(session).begin()


def test_begin_raises_when_no_link() -> None:
    session = make_begin_session(FakeResponse(200, {"token": "t"}))
    with pytest.raises(QrLoginError, match="没有返回链接"):
        QrLogin(session).begin()


def check_with(response: FakeResponse, *, z_c0: str | None = None):
    session = FakeSession({("GET", "scan_info"): response})
    if z_c0:
        session.cookies.set("z_c0", z_c0, domain=".zhihu.com")
    flow = QrLogin(session)
    return flow.check(Challenge(token="tok", link="https://example.com"))


def test_waiting() -> None:
    result = check_with(FakeResponse(200, {"status": 0}))
    assert result.state is LoginState.WAITING


def test_scanned() -> None:
    result = check_with(FakeResponse(200, {"status": 1}))
    assert result.state is LoginState.SCANNED
    assert "确认" in result.message


def test_confirmed_by_set_cookie() -> None:
    result = check_with(FakeResponse(200, {}), z_c0="zc0-value")
    assert result.state is LoginState.CONFIRMED
    assert result.cookies and result.cookies["z_c0"] == "zc0-value"


def test_confirmed_by_access_token() -> None:
    result = check_with(FakeResponse(200, {"access_token": "at", "user_id": "1"}))
    assert result.state is LoginState.CONFIRMED
    assert result.cookies is not None


def test_expired() -> None:
    assert check_with(FakeResponse(410, None, "")).state is LoginState.EXPIRED


def test_risk_control() -> None:
    body = '{"error":{"code":40352,"need_login":true,"redirect":"https://x/account/unhuman?from=anticrawl"}}'
    result = check_with(FakeResponse(403, None, body))
    assert result.state is LoginState.RISK
    assert "人机验证" in result.message


def test_unexpected_status_is_error() -> None:
    result = check_with(FakeResponse(500, None, ""))
    assert result.state is LoginState.ERROR
