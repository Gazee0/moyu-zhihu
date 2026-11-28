"""登录页：从浏览器读取登录态，或粘贴 Cookie。

扫码登录已移除（知乎扫码接口在不少网络下直接风控），
现在只保留浏览器读取与 Cookie 粘贴两条路。
"""

from __future__ import annotations

import threading

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Input, Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, Client
from ..auth.browser_cookies import import_browser_cookies, parse_cookie_text
from ..auth.browser_window import capture_cookies_via_window
from ..config import config_dir
from ..session import Session, save_session
from . import palette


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
    """登录入口：浏览器窗口登录 / 本机浏览器读取 / Cookie 粘贴（方向键 + Enter 选择）。"""

    BINDINGS = [
        Binding("enter", "choose", "确认", priority=True),
        ("q", "app.quit", "退出"),
    ]

    METHODS = [
        ("窗口登录", "打开一个专用浏览器窗口登录（最稳，不碰现有浏览器，Windows / macOS 通用）"),
        ("浏览器读取", "从本机已登录的浏览器读取（Firefox 直接读；Chromium 系可能因加密读不到）"),
        ("粘贴 Cookie", "支持 Cookie 头、curl 命令、JSON"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._cancel_login = threading.Event()

    def compose(self) -> ComposeResult:
        with Vertical(id="login"):
            yield Static("登录知乎", id="login-title")
            yield Static(id="login-status")
            yield ListView(id="login-methods")
            yield Static(id="login-hint")
        yield Footer()

    def on_mount(self) -> None:
        view = self.query_one("#login-methods", ListView)
        for title, description in self.METHODS:
            view.append(ListItem(Label(self._method_text(title, description))))
        view.index = 0
        view.focus()
        self._set_status("请选择登录方式")
        self._set_hint("↑↓ 选择，Enter 确认")

    def _method_text(self, title: str, description: str) -> Text:
        text = Text()
        text.append(title, style=f"bold {palette.title(self.app)}")
        text.append("\n" + description, style=palette.body(self.app))
        return text

    # ---- 选择 ----

    def action_choose(self) -> None:
        index = self.query_one("#login-methods", ListView).index or 0
        if index == 0:
            self.action_window_login()
        elif index == 1:
            self.action_browser_login()
        else:
            self.action_cookie_login()

    # ---- 专用浏览器窗口（CDP）----

    def action_window_login(self) -> None:
        self._cancel_login.clear()
        self._set_status("正在打开专用浏览器窗口…")
        self._set_hint("在弹出的窗口里登录知乎，登录成功后自动继续　Esc 取消")
        self.run_window_login()

    @work(thread=True, group="browser-login", exclusive=True)
    def run_window_login(self) -> None:
        result = capture_cookies_via_window(
            profile_dir=config_dir() / "browser-profile",
            status=lambda message: self._post(self._set_status, message),
            should_stop=self._cancel_login.is_set,
        )
        if result is None:
            self._post(self._window_login_failed)
            return
        client = Client(result.cookies)
        try:
            client.fill_missing_cookies()
            user = client.me()
        except (AuthError, ApiError) as exc:
            self._post(self._browser_fail, f"窗口里的登录态无效：{exc}")
            return
        finally:
            client.close()
        session = save_session(client.cookies or result.cookies, user)
        self._post(self._browser_done, session, result.browser)

    def _window_login_failed(self) -> None:
        self._set_status("窗口登录没有完成（取消、关闭了窗口或超时）")
        self._set_hint("按 Enter 重试，或 ↑↓ 换一种方式")

    # ---- 本机浏览器读取 ----

    def action_browser_login(self) -> None:
        self._set_status("正在读取浏览器 Cookie…")
        self._set_hint("Firefox 直接读；Chromium 系需要解密数据库（macOS 可能弹一次钥匙串授权）")
        self.read_browser()

    @work(thread=True, group="browser-login")
    def read_browser(self) -> None:
        report = import_browser_cookies()
        if not report.cookies.get("z_c0"):
            self._post(self._browser_need_login, report.summary())
            return
        client = Client(report.cookies)
        try:
            client.fill_missing_cookies()
            user = client.me()
        except (AuthError, ApiError) as exc:
            self._post(self._browser_fail, f"浏览器里的登录态无效：{exc}")
            return
        finally:
            client.close()
        session = save_session(client.cookies or report.cookies, user)
        self._post(self._browser_done, session, report.source)

    def _browser_done(self, session: Session, source: str) -> None:
        self.app.notify_once(f"已从 {source} 读取登录态")
        self.app.on_logged_in(session)

    def _browser_need_login(self, reason: str) -> None:
        """没读到就帮用户把登录页打开，登录完再按一次 b。"""
        self._set_status(f"没读到登录态：{reason}")
        self._set_hint("按 Enter 重试；Chrome/Edge 运行中会锁住 cookie 库，换「窗口登录」更稳")
        self.app.open_url("https://www.zhihu.com/signin")

    def _browser_fail(self, message: str) -> None:
        self._set_status(message)
        self._set_hint("按 Enter 重试，或 ↑↓ 换一种方式")

    # ---- Cookie 粘贴 ----

    def action_cookie_login(self) -> None:
        self.app.push_screen(CookieModal(), self._on_cookie)

    def _on_cookie(self, session: Session | None) -> None:
        if session:
            self.app.on_logged_in(session)

    # ---- 其它 ----

    def on_key(self, event) -> None:
        """esc：取消进行中的窗口登录；从设置页进来时返回上一页。"""
        if event.key != "escape":
            return
        self._cancel_login.set()  # 有窗口登录在跑就让它停下
        if len(self.app.screen_stack) > 1:
            self.dismiss(None)
            event.stop()

    def _set_status(self, message: str | Text) -> None:
        content = message if isinstance(message, Text) else Text(message)
        self.query_one("#login-status", Static).update(content)

    def _set_hint(self, message: str | Text) -> None:
        content = (
            message
            if isinstance(message, Text)
            else Text(message, style=palette.body(self.app))
        )
        self.query_one("#login-hint", Static).update(content)

    def _post(self, fn, *args) -> None:
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass
