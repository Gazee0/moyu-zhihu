"""HTTP 客户端底座（B1 只做登录校验，B2 再补业务接口）。

设计要点：
- 单 Session + 锁，避免 requests 的线程安全问题
- 全局限速（默认 150ms 间隔），降低触发风控的概率
- 错误分成 AuthError / RiskBlocked / ApiError 三类，上层只关心这三类
"""

from __future__ import annotations

import threading
import time
from typing import Any

import requests

BASE = "https://www.zhihu.com"
API_V4 = f"{BASE}/api/v4"

DEFAULT_TIMEOUT = 15
DEFAULT_MIN_INTERVAL = 0.15
RETRY_STATUS = {429, 500, 502, 503, 504}

CHROME_VERSION = "145"


def browser_headers() -> dict[str, str]:
    """与浏览器一致的请求头。UA 与 sec-ch-ua 必须同版本，否则指纹矛盾更容易被拦。"""
    return {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{CHROME_VERSION}.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": f"{BASE}/",
        "sec-ch-ua": (
            f'"Not:A-Brand";v="99", "Google Chrome";v="{CHROME_VERSION}", '
            f'"Chromium";v="{CHROME_VERSION}"'
        ),
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
    }


class ApiError(Exception):
    """接口返回了非预期状态。message 直接给用户看。"""

    def __init__(self, message: str, *, status: int = 0, code: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class AuthError(ApiError):
    """登录态失效（401），上层应跳登录页。"""


class RiskBlocked(ApiError):
    """触发知乎反爬人机验证（403 + code 40352）。"""


class Client:
    """带限速与错误分类的知乎接口客户端。"""

    def __init__(
        self,
        cookies: dict[str, str] | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        session: requests.Session | None = None,
    ) -> None:
        self.timeout = timeout
        self.min_interval = min_interval
        self._lock = threading.RLock()
        self._last_call = 0.0
        self.session = session or requests.Session()
        self.session.headers.update(browser_headers())
        if cookies:
            self.set_cookies(cookies)

    # ---- 会话 ----

    def set_cookies(self, cookies: dict[str, str]) -> None:
        for name, value in cookies.items():
            self.session.cookies.set(name, value, domain=".zhihu.com")
        xsrf = cookies.get("_xsrf")
        if xsrf:
            self.session.headers["x-xsrftoken"] = xsrf

    @property
    def cookies(self) -> dict[str, str]:
        return {c.name: c.value for c in self.session.cookies}

    def close(self) -> None:
        self.session.close()

    # ---- 请求 ----

    def _throttle(self) -> None:
        gap = self.min_interval - (time.monotonic() - self._last_call)
        if gap > 0:
            time.sleep(gap)
        self._last_call = time.monotonic()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """发请求并返回 JSON。失败按 AuthError / RiskBlocked / ApiError 抛出。"""
        attempts = 0
        while True:
            with self._lock:
                self._throttle()
                try:
                    resp = self.session.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        headers=headers,
                        timeout=self.timeout,
                    )
                except requests.RequestException as exc:
                    raise ApiError(f"网络请求失败：{exc}") from exc

            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError as exc:
                    raise ApiError("接口返回的不是 JSON", status=200) from exc

            # 非 200：先判断是不是登录失效/风控
            payload = _json_or_none(resp)
            if resp.status_code == 401:
                raise AuthError("登录已失效，请重新登录", status=401)
            if resp.status_code == 403:
                raise _forbidden(payload)
            if resp.status_code in RETRY_STATUS and attempts < 2:
                attempts += 1
                time.sleep(0.5 * attempts)
                continue

            message = _error_message(payload) or f"接口返回 {resp.status_code}"
            raise ApiError(message, status=resp.status_code)

    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        return self.request("GET", url, params=params, headers=headers)

    def post(self, url: str, json_body: dict[str, Any] | None = None) -> Any:
        return self.request("POST", url, json_body=json_body)

    # ---- 业务（B1 只用 me）----

    def me(self) -> dict[str, Any]:
        """当前登录用户。401/403 会被转成对应异常。"""
        data = self.get(f"{API_V4}/me")
        return data if isinstance(data, dict) else {}

    def fill_missing_cookies(self) -> None:
        """只有 z_c0 时，访问首页把 _xsrf / d_c0 补齐。"""
        cookies = self.cookies
        if not cookies.get("z_c0") or ("_xsrf" in cookies and "d_c0" in cookies):
            return
        try:
            self.get(f"{BASE}/")
        except ApiError:
            pass
        xsrf = self.cookies.get("_xsrf")
        if xsrf:
            self.session.headers["x-xsrftoken"] = xsrf


def _json_or_none(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _error_message(payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            msg = error.get("message")
            if isinstance(msg, str) and msg.strip():
                return msg.strip()
        msg = payload.get("message")
        if isinstance(msg, str) and msg.strip():
            return msg.strip()
    return ""


def _forbidden(payload: Any) -> ApiError:
    """403 分两种：风控人机验证（40352/anticrawl）与普通参数错误。"""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = error.get("code")
            redirect = str(error.get("redirect") or "")
            if code == 40352 or "anticrawl" in redirect:
                return RiskBlocked(
                    "知乎要求人机验证（网络环境异常），扫码登录暂时不可用",
                    status=403,
                    code=40352,
                )
            if error.get("need_login") is True:
                return AuthError("需要重新登录", status=403)
            if isinstance(error.get("message"), str):
                return ApiError(error["message"], status=403, code=code or 0)
    return ApiError("请求被拒绝（403）", status=403)
