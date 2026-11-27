"""扫码登录状态机（不依赖 UI，可在测试里注入假 session）。

流程来自实测：
1. GET  /signin                     拿 _xsrf 等基础 cookie
2. POST /udid                       补齐 d_c0
3. GET  /api/v3/oauth/captcha/v2    扫码确认流程需要 capsion_ticket
4. POST /api/v3/account/api/login/qrcode          → {token, link, expires_at}
5. GET  .../qrcode/{token}/scan_info              → status 0 未扫 / 1 已扫待确认 / 确认后下发 z_c0

注意：第 5 步可能返回 403 + code 40352（anticrawl 人机验证），那是网络环境风控，
不是代码问题，会以 RiskBlocked 抛给上层。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import requests

from ..api.client import BASE, browser_headers

QR_API = f"{BASE}/api/v3/account/api/login/qrcode"
CAPTCHA_API = f"{BASE}/api/v3/oauth/captcha/v2?type=captcha_sign_in"


class LoginState(str, Enum):
    WAITING = "waiting"      # 还没扫
    SCANNED = "scanned"      # 扫了，等手机上点确认
    CONFIRMED = "confirmed"  # 登录成功
    EXPIRED = "expired"      # 二维码过期
    RISK = "risk"            # 触发人机验证，扫码这条路走不通
    ERROR = "error"          # 其他错误


@dataclass(slots=True)
class Challenge:
    token: str
    link: str
    expires_at: int = 0


class QrLoginError(Exception):
    """创建二维码失败。"""


@dataclass(slots=True)
class PollResult:
    state: LoginState
    message: str = ""
    cookies: dict[str, str] | None = None


class QrLogin:
    """一次扫码登录尝试。"""

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.session.headers.update(browser_headers())
        self.session.headers.update(
            {
                "Referer": f"{BASE}/signin",
                "Origin": BASE,
                "x-requested-with": "fetch",
            }
        )

    # ---- 内部 ----

    def _quiet(self, method: str, url: str, **kwargs: Any) -> requests.Response | None:
        try:
            return self.session.request(method, url, timeout=15, **kwargs)
        except requests.RequestException:
            return None

    @property
    def cookies(self) -> dict[str, str]:
        return {c.name: c.value for c in self.session.cookies}

    # ---- 对外 ----

    def begin(self) -> Challenge:
        """准备会话并创建二维码。失败抛 QrLoginError。"""
        self._quiet("GET", f"{BASE}/signin")
        self._quiet("POST", f"{BASE}/udid", json={})
        self._quiet("GET", CAPTCHA_API)

        xsrf = self.session.cookies.get("_xsrf")
        if xsrf:
            self.session.headers["x-xsrftoken"] = xsrf

        resp = self._quiet("POST", QR_API, json={})
        if resp is None:
            raise QrLoginError("无法连接知乎，请检查网络")

        # 400 常见于短时间连续取码被限流，退避重试一次
        if resp.status_code == 400:
            import time

            time.sleep(1.5)
            resp = self._quiet("POST", QR_API, json={}) or resp

        if resp.status_code != 200:
            message = _error_text(resp)
            if resp.status_code == 403 and "40352" in resp.text:
                raise QrLoginError("知乎要求人机验证，扫码登录暂不可用")
            raise QrLoginError(message or f"获取二维码失败（HTTP {resp.status_code}）")

        try:
            data = resp.json()
        except ValueError as exc:
            raise QrLoginError("二维码接口返回异常") from exc

        token = data.get("token") or data.get("qrcode_token")
        link = data.get("link") or ""
        if not token or not link:
            raise QrLoginError("二维码接口没有返回链接")

        # 轮询阶段的请求头要与浏览器 fetch 一致
        self.session.headers.update(
            {
                "Referer": f"{BASE}/signin?next=%2F",
                "Accept": "*/*",
                "sec-fetch-dest": "empty",
                "sec-fetch-mode": "cors",
                "sec-fetch-site": "same-origin",
                "x-zse-93": "101_3_3.0",
            }
        )
        return Challenge(token=str(token), link=str(link), expires_at=int(data.get("expires_at") or 0))

    def check(self, challenge: Challenge) -> PollResult:
        """轮询一次扫码状态。"""
        xsrf = self.session.cookies.get("_xsrf")
        if xsrf:
            self.session.headers["x-xsrftoken"] = xsrf

        try:
            resp = self.session.get(f"{QR_API}/{challenge.token}/scan_info", timeout=10)
        except requests.RequestException as exc:
            return PollResult(LoginState.ERROR, f"轮询失败：{exc}")

        if resp.status_code in (404, 410):
            return PollResult(LoginState.EXPIRED, "二维码已过期")

        if resp.status_code == 403:
            payload = _payload(resp)
            error = payload.get("error") if isinstance(payload, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            if code == 40352 or "anticrawl" in resp.text:
                return PollResult(
                    LoginState.RISK,
                    "知乎要求人机验证（网络环境异常），扫码登录暂不可用",
                )
            return PollResult(LoginState.ERROR, _error_text(resp) or "请求被拒绝（403）")

        if resp.status_code != 200:
            return PollResult(LoginState.ERROR, f"轮询失败（HTTP {resp.status_code}）")

        cookies = self.cookies
        if cookies.get("z_c0"):
            return PollResult(LoginState.CONFIRMED, "登录成功", cookies)

        payload = _payload(resp)
        if not isinstance(payload, dict):
            return PollResult(LoginState.WAITING, "等待扫码")

        if payload.get("access_token") or payload.get("user_id") is not None:
            return PollResult(LoginState.CONFIRMED, "登录成功", self.cookies)
        if payload.get("z_c0"):
            self.session.cookies.set("z_c0", str(payload["z_c0"]), domain=".zhihu.com")
            return PollResult(LoginState.CONFIRMED, "登录成功", self.cookies)

        status = payload.get("status")
        if status == 1:
            return PollResult(LoginState.SCANNED, "已扫码，请在手机上点「确认登录」")
        if status == 0:
            return PollResult(LoginState.WAITING, "等待扫码")
        return PollResult(LoginState.WAITING, "等待扫码")

    def close(self) -> None:
        self.session.close()


def _payload(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _error_text(resp: requests.Response) -> str:
    payload = _payload(resp)
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return str(error["message"])
        if isinstance(payload.get("message"), str):
            return str(payload["message"])
    return ""
