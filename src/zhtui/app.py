"""应用入口：主题、会话、屏幕栈、全局动作。

主屏在 `ui/home.py`，登录在 `ui/login.py`，这里只做装配。
"""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static

from . import __version__
from .api.client import ApiError, AuthError, Client
from .config import APP_NAME, Config, config_file
from .render import inline
from .session import Session, clear_session, load_session
from .theme import THEMES
from .ui.home import HomeScreen

PROJECT_HINT = "https://github.com/edy/zhtui"

_UNSET = object()  # 区分「没传 session」与「明确要求未登录」


class HelpScreen(ModalScreen):
    """帮助与免责声明。"""

    BINDINGS = [("escape,q,question_mark", "app.pop_screen", "关闭")]

    def compose(self) -> ComposeResult:
        body = Text()
        body.append(f"知乎终端 zht   v{__version__}\n\n", style="bold")

        body.append("快捷键\n\n", style="bold")
        shortcuts = (
            (
                "全局",
                (
                    ("q", "退出"),
                    ("?", "帮助"),
                    ("b", "老板键（再按一次回来）"),
                    ("1 / 2", "推荐 / 热榜"),
                    ("s", "设置"),
                ),
            ),
            (
                "推荐 / 热榜",
                (
                    ("↑ ↓", "选择上一条 / 下一条"),
                    ("⏎", "打开阅读"),
                    ("space", "展开 / 收起（仅推荐）"),
                    ("o", "浏览器打开"),
                    ("r / R", "刷新"),
                ),
            ),
            (
                "阅读页",
                (
                    ("Esc", "返回"),
                    ("↑ ↓", "选择上一条 / 下一条"),
                    ("space", "展开 / 收起"),
                    ("c", "评论"),
                    ("o", "浏览器打开"),
                    ("r / R", "刷新"),
                ),
            ),
            (
                "文章页",
                (
                    ("Esc", "返回"),
                    ("↑ ↓", "上下滚动"),
                    ("space / PgDn", "翻页"),
                    ("g / G", "跳到顶部 / 底部"),
                    ("c", "评论"),
                    ("o", "浏览器打开"),
                    ("r / R", "刷新"),
                ),
            ),
            (
                "评论页",
                (
                    ("Esc", "返回"),
                    ("↑ ↓", "选择上一条 / 下一条"),
                    ("space", "展开 / 收起回复"),
                    ("t", "切换排序（默认 / 最新）"),
                    ("o", "浏览器打开"),
                    ("r / R", "刷新"),
                ),
            ),
            (
                "设置",
                (
                    ("Esc", "返回"),
                    ("⏎ / space", "修改"),
                ),
            ),
            (
                "登录",
                (
                    ("⏎", "确认"),
                    ("q", "退出"),
                ),
            ),
        )
        for group, items in shortcuts:
            body.append(f"{group}\n", style="bold")
            for keys, desc in items:
                body.append(f"  {keys:<14}", style="bold")
                body.append(f"{desc}\n", style="dim")
            body.append("\n")
        body.append("\n提示：终端字号由终端模拟器控制，用 Cmd/Ctrl +/- 调整。\n", style="dim")
        body.append(f"图片：{inline.describe(inline.detect())}\n\n", style="dim")

        body.append("说明\n", style="bold")
        body.append(
            "本工具是非官方客户端，数据来自知乎公开接口，仅供个人学习与交流；"
            "不存储、不转载内容，登录凭证只保存在本机。\n",
            style="dim",
        )
        body.append(f"\n配置：{config_file()}\n", style="dim")
        body.append(f"项目：{PROJECT_HINT}\n", style="dim")

        with Vertical(id="dialog"):
            yield Label("帮助", id="dialog-title")
            with VerticalScroll(id="dialog-body"):
                yield Static(body)
            yield Static("Esc 关闭", id="dialog-hint")


class ZhtuiApp(App):
    """应用根对象。"""

    TITLE = "知乎"
    SUB_TITLE = "摸鱼版"

    CSS = """
    /* App / Screen 都不铺底色，界面直接用终端自己的背景 */
    App {
        background: transparent;
    }
    Screen {
        /* 不铺底色，直接用终端自己的背景，整块界面才不会像贴了一层灰膜 */
        background: transparent;
        color: $foreground;
    }
    /* 滚动条收窄到 1 格，别占掉正文宽度 */
    * {
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 1;
        scrollbar-color: $secondary;
        scrollbar-color-hover: $accent;
        scrollbar-color-active: $accent;
        scrollbar-background: transparent;
    }
    /* Textual 自带的填充背景（Footer、弹层遮罩、悬浮高亮）也清掉 */
        ModalScreen { background: transparent; }
    ListItem.-hovered { background: transparent; }
    #tabbar {
        height: 1;
        padding: 0 1;
        background: transparent;
    }
    .gap { height: 1; }
    #tabs { width: auto; color: $text-muted; }
    #who { width: 1fr; text-align: right; color: $text-muted; }
    #main { height: 1fr; }
    /* 两个标签各用一个 ListView：切换只切显示，不重建列表 */
    #list-feed, #list-hot {
        /* 热榜是左右两列，各占一半（右列的 1 格分隔线算在右列里） */
        width: 50%;
        /* 列表区不要底色：ListView 默认是 $surface，聚焦时还会叠 5% 前景 tint，都去掉 */
        background: transparent;
        background-tint: $foreground 0%;
        border: none;
        padding: 0;
    }
    #list-feed { display: none; }
    /* Label 默认按内容撑宽，必须钉成 100% 才会按列表宽度换行 */
    #list-feed Label, #list-hot Label { width: 100%; text-wrap: nowrap; }
    #answers Label, #comments Label, #settings Label, #login-methods Label { width: 100%; }
    #list-feed Label, #list-hot Label, #answers Label, #comments Label,
    #settings Label, #login-methods Label {
        border-left: blank $surface;
        padding-left: 1;
    }
    /* 选中项不用整行底色，统一用左侧竖线 */
    #list-feed ListItem, #list-hot ListItem, #answers ListItem, #comments ListItem,
    #settings ListItem, #login-methods ListItem {
        background: transparent;
    }
    /* 条目间距用 margin（在边框外），选中竖线就不会把空行也包进去 */
    #list-feed ListItem, #answers ListItem, #comments ListItem { margin-bottom: 1; }
    /* 最后一条不留尾距，否则列表底部会多出一行空白 */
    #list-feed ListItem:last-child,
    #answers ListItem:last-child,
    #comments ListItem:last-child { margin-bottom: 0; }
    #list-feed ListItem.-highlight, #list-hot ListItem.-highlight,
    #answers ListItem.-highlight, #comments ListItem.-highlight,
    #settings ListItem.-highlight, #login-methods ListItem.-highlight {
        background: transparent;
    }
    #list-feed ListItem.-highlight Label, #list-hot ListItem.-highlight Label,
    #answers ListItem.-highlight Label, #comments ListItem.-highlight Label,
    #settings ListItem.-highlight Label, #login-methods ListItem.-highlight Label {
        background: transparent;
        border-left: heavy $primary;
    }
    #preview {
        width: 1fr;
        border-left: solid $panel;
    }
    /* 推荐模式：卡片流，不需要右侧预览 */
    HomeScreen.feed-mode #preview { display: none; }
    HomeScreen.feed-mode #list-feed { display: block; width: 100%; }
    HomeScreen.feed-mode #list-hot { display: none; }
    /* 推荐卡片里的正文要自动换行，热榜的标题行才需要 nowrap */
    HomeScreen.feed-mode #list-feed Label { text-wrap: wrap; }
    #preview-scroll {
        width: 1fr;
        height: 1fr;
        padding: 0 1;
    }
    #preview-body { height: auto; padding: 1 1; }
    #preview-image {
        width: 1fr;
        height: 0;
        display: none;
        padding: 0 1;
    }
    #image-hint {
        height: 1;
        display: none;
        padding: 0 1;
        color: $text-muted;
    }
    #statusbar {
        height: 1;
        padding: 0 1;
        background: transparent;
        color: $text-muted;
    }
    #reader { height: 1fr; }
    #question-panel {
        height: auto;
        padding: 0 1;
        background: transparent;
        border-bottom: solid $panel;
    }
    /* 列表背景跟页面一致，避免整块发亮像"全部选中" */
    #answers {
        height: 1fr;
        padding: 0 0;
        background: transparent;
        background-tint: $foreground 0%;
    }
    /* 选中项不再整行铺主色：只用左侧竖线提示 */
    /* 文章阅读页 */
    #article { height: 1fr; }
    #article-header {
        height: auto;
        padding: 0 1;
        border-bottom: solid $panel;
    }
    #article-body { height: 1fr; padding: 0 1; }
    #article-content { height: auto; width: 100%; }
    /* 老板键的掩护页：整块都是日志，没有边框和底栏 */
    #boss-log {
        height: 1fr;
        padding: 0 1;
        color: $text-muted;
    }
    #comments-page { height: 1fr; }
    #comments-header {
        height: auto;
        padding: 0 1;
        background: transparent;
        border-bottom: solid $panel;
    }
    #comments {
        height: 1fr;
        background: transparent;
        background-tint: $foreground 0%;
    }

    #settings-page { height: 1fr; }
    #settings-title { height: 1; padding: 0 1; }
    #settings {
        height: 1fr;
        background: transparent;
        background-tint: $foreground 0%;
    }
    #login {
        height: 1fr;
        padding: 0 1;
        align: center middle;
    }
    #login-title { text-style: bold; margin-bottom: 1; }
    .compact #login { padding: 0; }
    .compact #login-title { display: none; }
    #login-status { margin-top: 1; }
    #login-methods {
        height: auto;
        max-height: 12;
        margin-top: 1;
        background: transparent;
        background-tint: $foreground 0%;
    }
    #login-hint { color: $text-muted; dock: bottom; }
    #dialog-note { color: $text-muted; margin-bottom: 1; }
    #cookie-input { border: tall $primary; }
    #dialog-error { height: auto; min-height: 1; }
    HelpScreen { align: center middle; }
    #dialog {
        width: 64;
        max-height: 90%;
        height: auto;
        border: round $primary;
        background: transparent;
        padding: 1 2;
    }
    #dialog-title { text-style: bold; margin-bottom: 1; }
    #dialog-body { height: auto; max-height: 34; }
    #dialog-hint { color: $text-muted; margin-top: 1; }
    """

    BINDINGS = [
        ("q", "quit", "退出"),
        ("question_mark", "help", "帮助"),
        # 老板键：任何页面都能按，priority 让它在评论页等有同名键的地方也生效
        Binding("b", "boss", show=False, priority=True),
    ]
    ENABLE_COMMAND_PALETTE = False

    def __init__(
        self,
        config: Config | None = None,
        session: Session | None | object = _UNSET,
    ) -> None:
        super().__init__()
        self.config = config or Config.load()
        self.session: Session | None = load_session() if session is _UNSET else session  # type: ignore[assignment]
        self._api: Client | None = None
        self._title_before_boss = ""
        for theme in THEMES.values():
            self.register_theme(theme)
        self.theme = self.config.theme

    # ---- 生命周期 ----

    def on_mount(self) -> None:
        # 未登录也允许进主屏（游客模式），登录入口在设置里
        self.push_screen(HomeScreen())
        if self.session and not self.session.user:
            self.load_profile()

    @work(thread=True, group="profile")
    def load_profile(self) -> None:
        """导入的登录态没有昵称，启动后补一次 /me。"""
        session = self.session
        if not session:
            return
        try:
            user = self.api.me()
        except (AuthError, ApiError):
            return
        session.cookies = self.api.cookies or session.cookies
        session.user = user
        session.save()
        self.call_from_thread(self.refresh_identity)

    def refresh_identity(self) -> None:
        try:
            self.screen.query_one(HomeScreen)
        except Exception:
            return
        self.screen.show_identity()

    # ---- 接口客户端 ----

    @property
    def api(self) -> Client:
        """按当前登录态懒建客户端。调用方应在 worker 线程里用。"""
        if self._api is None:
            if not self.session:
                raise AuthError("未登录")
            client = Client(self.session.cookies)
            client.fill_missing_cookies()
            self._api = client
        return self._api

    def require_login(self) -> None:
        """接口报 401：先复核一次再决定，别让一次风控/限流把登录态删了。

        以前这里直接 clear_session()：任何一个接口返回 401（甚至只是知乎的
        风控 403）都会删掉 session.json 并写下登出标记，下次启动就要重新登录。
        """
        session = self.session
        if session is None or not session.cookies:
            self.notify_once("还没登录，请先在设置里登录")
            return
        self._recheck_session()

    @work(thread=True, group="auth-check", exclusive=True)
    def _recheck_session(self) -> None:
        session = self.session
        if session is None:
            return
        client = Client(session.cookies)
        try:
            user = client.me()
        except AuthError:
            self.call_from_thread(self._drop_session, "登录已失效，请在设置里重新登录")
            return
        except ApiError as exc:
            # 复核也失败（断网、被限流）：保守处理，登录态留着
            self.call_from_thread(
                self.notify_once, f"请求失败（{exc}），登录态已保留，稍后重试"
            )
            return
        finally:
            client.close()
        # /me 通过说明 cookie 还有效，刚才那次只是某个接口的偶发失败
        session.cookies = client.cookies or session.cookies
        session.user = user or session.user
        session.save()
        self.call_from_thread(self.refresh_identity)
        self.call_from_thread(self.notify_once, "刚才那次请求被限流，登录态仍然有效")

    def _drop_session(self, message: str) -> None:
        clear_session()
        self.session = None
        self._api = None
        if not isinstance(self.screen, HomeScreen):
            self.switch_screen(HomeScreen())
        self.notify_once(message)

    def on_logged_in(self, session: Session) -> None:
        """登录成功：换掉登录页，回主屏。"""
        self.session = session
        self._api = None
        self.switch_screen(HomeScreen())

    # ---- 全局动作 ----

    def open_url(self, url: str) -> None:
        webbrowser.open(url)

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())

    def logout(self) -> None:
        """登出：清本地登录态，回到最外层主屏（游客模式）。"""
        clear_session()
        self.session = None
        self._api = None
        self.switch_screen(HomeScreen())

    def action_settings(self) -> None:
        from .ui.settings import SettingsScreen

        if not isinstance(self.screen, SettingsScreen):
            self.push_screen(SettingsScreen())

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """焦点在输入框里时，老板键让位给文字输入。"""
        if action == "boss" and isinstance(self.focused, Input):
            return False
        return True

    def action_boss(self) -> None:
        """老板键：切到掩护页 / 再按一次回到原来的页面。"""
        from .ui.boss import BossScreen

        if isinstance(self.screen, BossScreen):
            self.pop_screen()
            if self._title_before_boss:
                self.title = self._title_before_boss
                self._title_before_boss = ""
            return
        self._title_before_boss = self.title
        self.push_screen(BossScreen())
        # 连终端标题一起换掉，扫一眼也看不出来
        self.title = "Windows PowerShell"

    def notify_once(self, message: str) -> None:
        """把提示写到当前屏幕的状态栏（没有就退回 toast）。"""
        try:
            bar = self.screen.query_one("#statusbar", Static)
        except Exception:
            self.notify(message)
            return
        bar.update(Text(message, style="dim"))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="zht", description="知乎终端客户端（摸鱼版）")
    parser.add_argument("--version", action="version", version=f"zht {__version__}")
    parser.add_argument(
        "--config-dir",
        metavar="DIR",
        help=f"覆盖配置目录（默认 ~/.config/{APP_NAME}）",
    )
    args = parser.parse_args(argv)

    if args.config_dir:
        os.environ["ZHTUI_CONFIG_DIR"] = str(Path(args.config_dir).expanduser())

    app = ZhtuiApp()
    try:
        app.run()
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
