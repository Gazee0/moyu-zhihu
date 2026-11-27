"""设置页：主题、图片、登录与登出都收在这里。"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Footer, Label, ListItem, ListView, Static

from ..session import clear_session
from . import palette
from .login import LoginScreen

THEME_LABEL = {"dark": "深色", "light": "浅色"}
IMAGE_LABEL = {"thumb": "显示缩略图", "none": "不显示"}


class SettingsScreen(Screen):
    BINDINGS = [
        ("escape", "app.pop_screen", "返回"),
        Binding("enter", "activate", "修改", priority=True),
        Binding("space", "activate", "修改", priority=True, show=False),
        Binding("j", "down", "下移", show=False),
        Binding("k", "up", "上移", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-page"):
            yield Static("设置", id="settings-title")
            yield ListView(id="settings")
        yield Static(id="settings-status")
        yield Footer()

    def on_mount(self) -> None:
        self.fill()
        self.query_one("#settings", ListView).focus()

    # ---- 列表 ----

    def rows(self) -> list[tuple[str, str]]:
        config = self.app.config
        session = self.app.session
        return [
            ("主题", THEME_LABEL.get(config.theme, config.theme)),
            ("图片", IMAGE_LABEL.get(config.image_mode, config.image_mode)),
            ("登录", session.name if session else "未登录"),
            ("登出", "退出当前账号" if session else "—"),
        ]

    def render_row(self, index: int, label: str, value: str) -> Text:
        text = Text()
        text.append(f" {index} ", style=palette.body(self.app))
        text.append(f"{label:<4}", style=f"bold {palette.title(self.app)}")
        text.append("   ")
        text.append(value, style=palette.name(self.app))
        return text

    def fill(self, select: int = 0) -> None:
        view = self.query_one("#settings", ListView)
        view.clear()
        for index, (label, value) in enumerate(self.rows(), 1):
            view.append(ListItem(Label(self.render_row(index, label, value))))
        if len(view.children):
            view.index = min(select, len(view.children) - 1)

    def refresh_rows(self) -> None:
        """原地刷新各行文字，避免重建列表丢掉选中态。"""
        view = self.query_one("#settings", ListView)
        for index, (label, value) in enumerate(self.rows(), 1):
            if index - 1 < len(view.children):
                view.children[index - 1].query_one("Label").update(
                    self.render_row(index, label, value)
                )

    def set_status(self, message: str) -> None:
        self.query_one("#settings-status", Static).update(
            Text(message, style=palette.body(self.app))
        )

    # ---- 交互 ----

    def action_activate(self) -> None:
        index = self.query_one("#settings", ListView).index or 0
        if index == 0:
            self.toggle_theme()
        elif index == 1:
            self.toggle_image()
        elif index == 2:
            self.app.push_screen(LoginScreen())
        elif index == 3:
            self.logout()

    def toggle_theme(self) -> None:
        config = self.app.config
        config.theme = "light" if config.theme == "dark" else "dark"
        config.save()
        self.app.theme = config.theme
        self.refresh_rows()
        self.set_status(f"已切换为{THEME_LABEL[config.theme]}主题")

    def toggle_image(self) -> None:
        config = self.app.config
        config.image_mode = "none" if config.image_mode == "thumb" else "thumb"
        config.save()
        self.refresh_rows()
        self.set_status(f"图片：{IMAGE_LABEL[config.image_mode]}")

    def logout(self) -> None:
        if not self.app.session:
            self.set_status("当前未登录")
            return
        clear_session()
        self.app.session = None
        self.app._api = None
        self.app.switch_screen(LoginScreen())

    def action_down(self) -> None:
        self.query_one("#settings", ListView).action_cursor_down()

    def action_up(self) -> None:
        self.query_one("#settings", ListView).action_cursor_up()
