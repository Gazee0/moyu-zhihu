"""应用入口与主屏骨架（B0）。

现在只有外壳：顶栏、标签栏、占位区、状态栏。后续块往里填列表、阅读器、评论。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Label, Static

from . import __version__
from .config import APP_NAME, Config, config_file
from .theme import THEMES

PROJECT_HINT = "https://github.com/edy/zhtui"


class HelpScreen(ModalScreen):
    """帮助与免责声明。"""

    BINDINGS = [("escape,q,question_mark", "app.pop_screen", "关闭")]

    def compose(self) -> ComposeResult:
        body = Text()
        body.append(f"知乎终端 zz   v{__version__}\n\n", style="bold")

        body.append("快捷键\n", style="bold")
        for keys, desc in (
            ("1 / 2", "热榜 / 推荐"),
            ("j/k ↑↓", "上下移动"),
            ("Enter", "打开阅读"),
            ("c", "查看评论"),
            ("v", "赞同"),
            ("n / p", "下一篇 / 上一篇回答"),
            ("s", "设置"),
            ("m", "老板键"),
            ("r", "刷新"),
            ("q", "退出"),
        ):
            body.append(f"  {keys:<10}", style="bold")
            body.append(f"{desc}\n", style="dim")
        body.append("\n提示：终端字号由终端模拟器控制，用 Cmd/Ctrl +/- 调整。\n\n", style="dim")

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


class HomeScreen(Screen):
    """主屏占位：B4 会替换成「列表 + 预览」双栏。"""

    BINDINGS = [
        ("q", "app.quit", "退出"),
        ("question_mark", "app.help", "帮助"),
        ("s", "settings", "设置"),
        ("m", "boss", "老板键"),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(Text("知乎 · 摸鱼", style="bold"), id="brand")
            yield Static("未登录", id="who")
        yield Static(id="tabs")
        with Vertical(id="body"):
            yield Static(id="placeholder")
        yield Static(id="statusbar")
        yield Footer()

    def on_mount(self) -> None:
        tabs = Text()
        tabs.append(" 1 热榜 ", style="reverse bold")
        tabs.append("   ")
        tabs.append(" 2 推荐 ", style="dim")
        self.query_one("#tabs", Static).update(tabs)

        self.query_one("#placeholder", Static).update(self._placeholder())
        self.set_status(f"骨架就绪 · 配置 {config_file()}")

    def _placeholder(self) -> Text:
        t = Text(justify="center")
        t.append(f"\n  zhtui v{__version__}  \n\n", style="bold")
        t.append("外壳已就绪，等待填入内容\n\n", style="dim")
        t.append("B1 扫码登录  →  B2 接口客户端  →  B3 渲染管道\n", style="dim")
        t.append("B4 列表双栏  →  B5 阅读页  →  B6 评论  →  B7 设置\n\n", style="dim")
        t.append("按 ? 查看帮助\n", style="dim")
        return t

    def set_status(self, message: str) -> None:
        self.query_one("#statusbar", Static).update(Text(message, style="dim"))

    def action_settings(self) -> None:
        self.set_status("设置页在 B7 实现")

    def action_boss(self) -> None:
        self.set_status("老板键在 B8 实现")


class ZhtuiApp(App):
    """应用根对象：注册主题、加载配置、挂主屏。"""

    TITLE = "知乎"
    SUB_TITLE = "摸鱼版"

    CSS = """
    Screen {
        background: $background;
        color: $foreground;
    }
    #topbar {
        height: 1;
        padding: 0 1;
        background: $panel;
    }
    #brand { width: 1fr; text-style: bold; }
    #who { width: auto; color: $text-muted; }
    #tabs {
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $text-muted;
    }
    #body {
        height: 1fr;
        padding: 1 2;
        align: center middle;
    }
    #placeholder {
        width: 100%;
        height: auto;
        border: round $primary;
        padding: 1 2;
        content-align: center middle;
    }
    #statusbar {
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text-muted;
    }
    HelpScreen { align: center middle; }
    #dialog {
        width: 64;
        max-height: 90%;
        height: auto;
        border: round $primary;
        background: $surface;
        padding: 1 2;
    }
    #dialog-title { text-style: bold; margin-bottom: 1; }
    #dialog-body { height: auto; max-height: 24; }
    #dialog-hint { color: $text-muted; margin-top: 1; }
    """

    BINDINGS = [("q", "quit", "退出"), ("question_mark", "help", "帮助")]
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, config: Config | None = None) -> None:
        super().__init__()
        self.config = config or Config.load()
        for theme in THEMES.values():
            self.register_theme(theme)
        self.theme = self.config.theme

    def on_mount(self) -> None:
        self.push_screen(HomeScreen())

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="zz", description="知乎终端客户端（摸鱼版）")
    parser.add_argument("--version", action="version", version=f"zhtui {__version__}")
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
