"""登录页：从浏览器读取登录态，或粘贴 Cookie。

扫码登录已移除（知乎扫码接口在不少网络下直接风控），
现在只保留浏览器读取与 Cookie 粘贴两条路。
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Input, Label, Static

from ..api.client import ApiError, AuthError, Client
from ..auth.browser_cookies import import_from_browsers, parse_cookie_text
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
    """登录入口：浏览器读取 / Cookie 粘贴。"""

    BINDINGS = [
        ("b", "browser_login", "浏览器读取"),
        ("c", "cookie_login", "粘贴 Cookie"),
        ("q", "app.quit", "退出"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="login"):
            yield Static("登录知乎", id="login-title")
            yield Static(id="login-status")
            yield Static(id="login-hint")
        yield Footer()

    def on_mount(self) -> None:
        self._set_status("请选择登录方式")
        self._set_hint(
            "b  从本机浏览器读取登录态（推荐，Chrome / Firefox）\n"
            "c  粘贴 Cookie（支持 Cookie 头、curl 命令、JSON）"
        )

    # ---- 浏览器读取 ----

    def action_browser_login(self) -> None:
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

    # ---- Cookie 粘贴 ----

    def action_cookie_login(self) -> None:
        self.app.push_screen(CookieModal(), self._on_cookie)

    def _on_cookie(self, session: Session | None) -> None:
        if session:
            self.app.on_logged_in(session)

    # ---- 其它 ----

    def on_key(self, event) -> None:
        """从设置页进来时可以 esc 返回；作为根屏幕时不做任何事。"""
        if event.key == "escape" and len(self.app.screen_stack) > 1:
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
