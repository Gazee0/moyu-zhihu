"""用浏览器自己的调试协议（CDP）读 cookie —— 绕开加密和文件锁。

背景：Chromium 系浏览器的 `Cookies` 库在 Windows 上从 Chrome 127 起可能用 v20
App-Bound 加密，密钥绑定浏览器进程，离线解不开；而且浏览器运行时会独占这个文件，
连拷都拷不出来。两条限制都没法在"读数据库"这条路上绕过。

这里的做法完全不同：启动一个使用**独立 profile** 的 Chromium 浏览器窗口，
让用户在里面正常登录知乎，然后用 `Network.getAllCookies` 直接向浏览器要明文
cookie —— 不解密、不读盘、不受锁影响。

Chrome 136+ 只允许在非默认 profile 上开远程调试，独立 profile 正好满足；
副作用是这个窗口和你日常用的浏览器互不干扰（可以选它自己的账号）。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ZHIHU_URL = "https://www.zhihu.com/"
LOGIN_URL = "https://www.zhihu.com/signin"
LOGIN_COOKIE = "z_c0"

_START_TIMEOUT = 40.0
_POLL_INTERVAL = 1.0


@dataclass(slots=True)
class WindowLogin:
    cookies: dict[str, str]
    browser: str


# ---------------------------------------------------------------- 找浏览器


def browser_candidates() -> list[tuple[str, Path]]:
    """(名字, 可执行文件) 候选列表，按优先级。"""
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        program_files = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        candidates: list[tuple[str, Path]] = []
        for base in program_files:
            candidates += [
                ("Chrome", base / "Google/Chrome/Application/chrome.exe"),
                ("Edge", base / "Microsoft/Edge/Application/msedge.exe"),
                ("Brave", base / "BraveSoftware/Brave-Browser/Application/brave.exe"),
                ("Chromium", base / "Chromium/Application/chrome.exe"),
            ]
        candidates += [
            ("Chrome", local / "Google/Chrome/Application/chrome.exe"),
            ("Edge", local / "Microsoft/Edge/Application/msedge.exe"),
        ]
        return candidates

    if sys.platform == "darwin":
        return [
            ("Chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")),
            ("Edge", Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")),
            ("Brave", Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")),
            ("Chromium", Path("/Applications/Chromium.app/Contents/MacOS/Chromium")),
        ]

    return [
        (name, Path(path))
        for name, path in (
            ("Chrome", shutil.which("google-chrome") or ""),
            ("Chrome", shutil.which("google-chrome-stable") or ""),
            ("Chromium", shutil.which("chromium") or ""),
            ("Chromium", shutil.which("chromium-browser") or ""),
            ("Edge", shutil.which("microsoft-edge") or ""),
            ("Brave", shutil.which("brave-browser") or ""),
        )
        if path
    ]


def find_browser() -> tuple[str, Path] | None:
    for name, path in browser_candidates():
        try:
            if path.is_file():
                return name, path
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- CDP 客户端


class CdpError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_json(url: str, timeout: float = 2.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - 本机回环
        return json.loads(resp.read().decode("utf-8", "ignore"))


class CdpSession:
    """一个极简 CDP 客户端：够用就好（发命令、按 id 收结果）。"""

    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        import websocket  # 延迟导入，没装也不影响其它登录方式

        self._ws = websocket.create_connection(ws_url, timeout=timeout)
        self._next_id = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        request_id = self._next_id
        self._ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
        while True:
            raw = self._ws.recv()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if message.get("id") != request_id:
                continue  # 事件，或者别的命令的响应
            if "error" in message:
                raise CdpError(str(message["error"]))
            return message.get("result", {})

    def all_cookies(self) -> list[dict]:
        self.call("Network.enable")
        return list(self.call("Network.getAllCookies").get("cookies", []))

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:
            pass

    def __enter__(self) -> CdpSession:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def zhihu_cookies(cookies: list[dict]) -> dict[str, str]:
    """从 CDP 的 cookie 列表里挑出知乎的（含 z_c0）。"""
    picked: dict[str, str] = {}
    for cookie in cookies:
        domain = str(cookie.get("domain") or "")
        name = cookie.get("name")
        if "zhihu" not in domain or not name:
            continue
        picked[str(name)] = str(cookie.get("value") or "")
    return picked


# ---------------------------------------------------------------- 主流程


def _open_page(port: int, url: str) -> dict:
    """拿到（或新开）一个页面 target。"""
    base = f"http://127.0.0.1:{port}"
    targets = _http_json(f"{base}/json/list")
    pages = [t for t in targets if t.get("type") == "page"]
    for page in pages:
        if url.split("//")[-1].split("/")[0] in str(page.get("url") or ""):
            return page
    try:
        # 新版 Chrome 要求 PUT
        request = urllib.request.Request(f"{base}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(request, timeout=5) as resp:  # noqa: S310 - 本机回环
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:
        if pages:
            return pages[0]
        raise CdpError("打不开浏览器标签页")


def capture_cookies_via_window(
    *,
    url: str = LOGIN_URL,
    profile_dir: Path,
    timeout: float = 300.0,
    headless: bool = False,
    status: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    session_factory: Callable[[str], CdpSession] | None = None,
) -> WindowLogin | None:
    """开浏览器窗口等用户登录，返回拿到的知乎 cookie；失败返回 None。"""
    say = status or (lambda _msg: None)
    found = find_browser()
    if found is None:
        say("没找到 Chrome / Edge / Chromium，无法打开登录窗口")
        return None
    name, executable = found

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    command = [
        str(executable),
        f"--user-data-dir={profile_dir}",
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
    ]
    if headless:
        command.append("--headless=new")
    command.append(url)

    say(f"正在打开 {name} 登录窗口…")
    process = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    factory = session_factory or CdpSession
    try:
        deadline = time.monotonic() + _START_TIMEOUT
        while time.monotonic() < deadline:
            if process.poll() is not None:
                say("浏览器窗口被关闭了")
                return None
            if should_stop and should_stop():
                return None
            try:
                _http_json(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
                break
            except (urllib.error.URLError, OSError, ValueError):
                time.sleep(0.3)
        else:
            say("浏览器启动超时")
            return None

        say(f"请在打开的 {name} 窗口里登录知乎（登录后自动继续）")
        deadline = time.monotonic() + timeout
        page = _open_page(port, url)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                say("浏览器窗口被关闭了")
                return None
            if should_stop and should_stop():
                return None
            try:
                with factory(str(page["webSocketDebuggerUrl"])) as cdp:
                    cookies = zhihu_cookies(cdp.all_cookies())
            except Exception as exc:
                say(f"读取 cookie 失败，重试中（{exc}）")
                time.sleep(_POLL_INTERVAL)
                page = _open_page(port, url)
                continue
            if cookies.get(LOGIN_COOKIE):
                say("已拿到登录态")
                return WindowLogin(cookies=cookies, browser=name)
            time.sleep(_POLL_INTERVAL)
        say("等待登录超时")
        return None
    finally:
        _shutdown(process)


def _shutdown(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=10)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
