"""扫码登录页 + 粘贴 Cookie 弹层。

网络操作全部在 worker 线程，UI 只负责渲染与状态文案。
"""

from __future__ import annotations

import threading
import time

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Input, Label, Static

from ..api.client import ApiError, AuthError, Client
from ..auth import qr_render
from ..auth.browser_cookies import import_from_browsers, parse_cookie_text
from ..config import cache_dir
from ..auth.qrcode_flow import Challenge, LoginState, QrLogin, QrLoginError
from ..session import Session, parse_cookie_string, save_session

POLL_INTERVAL = 1.0
LOGIN_TIMEOUT = 180


class CookieModal(ModalScreen[Session | None]):
    """粘贴浏览器 Cookie 登录。校验通过后返回 Session。"""

    BINDINGS = [("escape", "cancel", "取消")]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("用 Cookie 登录", id="dialog-title")
            yield Static(
                Text(
                    "在浏览器登录知乎后：开发者工具 → Network → 任意请求 →\n"
                    "复制 Cookie 头粘贴（也支持直接粘贴 curl 命令或 JSON）。",
                    style="dim",
                ),
                id="dialog-note",
            )
            yield Input(placeholder="z_c0=...; _xsrf=...; d_c0=...", id="cookie-input")
            yield Static("", id="dialog-error")
            yield Static("Enter 登录   Esc 取消", id="dialog-hint")

    def on_mount(self) -> None:
        self.query_one("#cookie-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw = event.value.strip()
        if not raw:
            return
        self.query_one("#dialog-error", Static).update(Text("校验中…", style="dim"))
        self.query_one("#cookie-input", Input).disabled = True
        self.verify(raw)

    @work(thread=True, exclusive=True)
    def verify(self, raw: str) -> None:
        cookies = parse_cookie_text(raw)
        if not cookies.get("z_c0"):
            self.app.call_from_thread(self._fail, "没有找到 z_c0，请复制完整 Cookie")
            return
        client = Client(cookies)
        try:
            client.fill_missing_cookies()
            user = client.me()
        except (AuthError, ApiError) as exc:
            self.app.call_from_thread(self._fail, f"登录态无效：{exc}")
            return
        finally:
            client.close()
        session = save_session(client.cookies or cookies, user)
        self.app.call_from_thread(self.dismiss, session)

    def _fail(self, message: str) -> None:
        self.query_one("#dialog-error", Static).update(Text(message, style="bold red"))
        box = self.query_one("#cookie-input", Input)
        box.disabled = False
        box.focus()

    def action_cancel(self) -> None:
        self.dismiss(None)


class LoginScreen(Screen):
    """扫码登录主界面。"""

    BINDINGS = [
        ("escape", "back", "返回"),
        ("r", "restart", "重新生成"),
        ("b", "browser_login", "浏览器读取"),
        ("c", "cookie_login", "Cookie 登录"),
        ("o", "open_link", "浏览器打开"),
        ("q", "app.quit", "退出"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._stop = threading.Event()
        self._flow: QrLogin | None = None
        self._challenge: Challenge | None = None
        self._qr_png = False
        self._terminal_state = False

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="login"):
            yield Static("扫码登录知乎", id="login-title")
            yield Static("", id="qr")
            yield Static(Text("正在生成二维码…", style="dim"), id="login-status")
            yield Static(
                Text("扫码后确认 · b 从浏览器读取 · c 粘贴 Cookie · o 打开图片", style="dim"),
                id="login-hint",
            )
        yield Footer()

    def action_back(self) -> None:
        """从设置页进来时可以返回；作为根屏幕时什么都不做。"""
        if len(self.app.screen_stack) > 1:
            self.dismiss(None)

    def on_mount(self) -> None:
        # 矮终端（如 24 行）藏掉标题与留白，把空间让给二维码
        if self.app.size.height < 30:
            self.add_class("compact")
        self.set_interval(1.0, self._tick)
        self.start_login()

    def on_unmount(self) -> None:
        self._stop.set()
        if self._flow:
            self._flow.close()

    # ---- 流程 ----

    def _post(self, fn, *args) -> None:
        """从 worker 线程安全地回到主线程；页面已卸载时静默丢弃。"""
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass

    @work(thread=True, exclusive=True, group="login")
    def start_login(self) -> None:
        self._stop.clear()
        self._terminal_state = False
        self._post(self._set_status, "正在生成二维码…")
        self._post(self._set_qr, "")
        self._post(self._set_hint, "用知乎 App 扫码，然后在手机上点「确认登录」")

        flow = QrLogin()
        self._flow = flow
        try:
            challenge = flow.begin()
        except QrLoginError as exc:
            self._post(self._fail, str(exc))
            return

        self._challenge = challenge
        self._post(self._show_challenge, challenge)

        deadline = time.time() + LOGIN_TIMEOUT
        errors = 0
        while time.time() < deadline and not self._stop.is_set():
            time.sleep(POLL_INTERVAL)
            if self._stop.is_set():
                break
            result = flow.check(challenge)
            if result.state in (LoginState.WAITING, LoginState.SCANNED):
                self._post(self._set_status, result.message)
                errors = 0
                continue
            if result.state == LoginState.CONFIRMED and result.cookies:
                self._post(self._set_status, "登录成功，正在读取账号信息…")
                self._finish(flow, result.cookies)
                return
            if result.state == LoginState.EXPIRED:
                self._post(self._expired)
                return
            if result.state == LoginState.RISK:
                self._post(self._risk, result.message)
                return
            errors += 1
            if errors >= 3:
                self._post(self._fail, result.message or "轮询失败")
                return

        if not self._stop.is_set():
            self._post(self._expired)

    def _finish(self, flow: QrLogin, cookies: dict[str, str]) -> None:
        client = Client(cookies)
        try:
            client.fill_missing_cookies()
            user = client.me()
        except (AuthError, ApiError) as exc:
            self._post(self._fail, f"登录成功但读取账号失败：{exc}")
            return
        finally:
            client.close()
        session = save_session(client.cookies or cookies, user)
        self._post(self._logged_in, session)

    # ---- 主线程回调 ----

    def _logged_in(self, session: Session) -> None:
        self._terminal_state = True
        self._stop.set()
        self.app.on_logged_in(session)

    def _show_challenge(self, challenge: Challenge) -> None:
        self._qr_png = qr_render.save_png(challenge.link, cache_dir() / "login_qr.png")
        chrome = 3 if self.has_class("compact") else 5
        fitted = qr_render.fit(
            challenge.link, self.app.size.width, self.app.size.height, chrome=chrome
        )
        if fitted is None:
            self._set_qr("")
            self._set_status("终端大小放不下二维码")
            self._set_hint(self._png_hint())
            return
        art, _ = fitted
        self._set_qr(art)
        self._set_status("等待扫码")

    def _set_qr(self, art) -> None:
        self.query_one("#qr", Static).update(art)

    def _set_status(self, message: str | Text) -> None:
        content = message if isinstance(message, Text) else Text(message)
        self.query_one("#login-status", Static).update(content)

    def _set_hint(self, message: str | Text) -> None:
        content = message if isinstance(message, Text) else Text(message, style="dim")
        self.query_one("#login-hint", Static).update(content)

    def _expired(self) -> None:
        self._terminal_state = True
        self._set_status("二维码已过期")
        self._set_hint("按 r 重新生成二维码")

    def _risk(self, message: str) -> None:
        self._terminal_state = True
        self._set_status(Text(message, style="bold yellow"))
        self._set_hint(
            "网络环境被风控。按 b 从浏览器读取登录态、按 c 粘贴 Cookie，或换个网络再试。"
        )

    def _fail(self, message: str) -> None:
        self._terminal_state = True
        self._set_status(Text(message, style="bold red"))
        self._set_hint("按 r 重试、按 b 从浏览器读取，或按 c 粘贴 Cookie 登录")

    def _tick(self) -> None:
        """显示二维码剩余时间。"""
        challenge = self._challenge
        if self._terminal_state or not challenge or not challenge.expires_at:
            return
        left = challenge.expires_at - int(time.time())
        if left <= 0:
            return
        minutes, seconds = divmod(left, 60)
        status = self.query_one("#login-status", Static)
        current = status.content.plain if isinstance(status.content, Text) else str(status.content)
        base = current.split("　")[0]
        status.update(Text(f"{base}　剩余 {minutes:02d}:{seconds:02d}", style="dim"))

    # ---- 交互 ----

    def action_restart(self) -> None:
        if self._flow:
            self._flow.close()
            self._flow = None
        self._challenge = None
        self._terminal_state = False
        self._stop.set()
        self.start_login()

    def _png_hint(self) -> str:
        path = cache_dir() / "login_qr.png"
        return f"按 o 打开二维码图片{('（' + str(path) + '）') if self._qr_png else ''}，或按 c 粘贴 Cookie 登录"

    def action_open_link(self) -> None:
        """优先打开保存下来的二维码图片（手机可以直接扫屏幕）。"""
        path = cache_dir() / "login_qr.png"
        if self._qr_png and path.exists():
            self.app.open_url(path.as_uri())
        elif self._challenge:
            self.app.open_url(self._challenge.link)

    def action_cookie_login(self) -> None:
        self.app.push_screen(CookieModal(), self._on_cookie)

    def action_browser_login(self) -> None:
        """直接从本机浏览器读知乎 cookie（Firefox 明文 / Chrome 解密）。"""
        self._stop.set()
        self._terminal_state = True
        self._set_status("正在读取浏览器 Cookie…")
        self._set_hint("Firefox 直接读；Chrome 可能弹一次钥匙串授权")
        self.read_browser()

    @work(thread=True, group="browser-login")
    def read_browser(self) -> None:
        cookies, source = import_from_browsers()
        if not cookies.get("z_c0"):
            self._post(self._browser_need_login)
            return
        client = Client(cookies)
        try:
            client.fill_missing_cookies()
            user = client.me()
        except (AuthError, ApiError) as exc:
            self._post(self._browser_fail, f"浏览器里的登录态无效：{exc}")
            return
        finally:
            client.close()
        session = save_session(client.cookies or cookies, user)
        self._post(self._browser_done, session, source)

    def _browser_done(self, session: Session, source: str) -> None:
        self._terminal_state = True
        self._stop.set()
        self.app.notify_once(f"已从 {source} 读取登录态")
        self.app.on_logged_in(session)

    def _browser_need_login(self) -> None:
        """没读到就帮用户把登录页打开，登录完再按一次 b。"""
        self._set_status("没读到知乎登录态，已在浏览器打开登录页。登录后再按 b。")
        self._set_hint("也可以按 c 粘贴 Cookie（支持 curl 命令 / JSON）")
        self.app.open_url("https://www.zhihu.com/signin")

    def _browser_fail(self, message: str) -> None:
        self._set_status(message)
        self._set_hint("按 c 粘贴 Cookie，或换个浏览器登录后再按 b")

    def _on_cookie(self, session: Session | None) -> None:
        if session:
            self._terminal_state = True
            self._stop.set()
            self.app.on_logged_in(session)
