"""页面通用件：底部状态栏、跨线程回调、日期与摘要。"""

from __future__ import annotations

from datetime import datetime

from rich.text import Text
from textual.widgets import Static

from ..render import html as html_render

STATUS_ID = "statusbar"


def fmt_date(ts: int) -> str:
    """时间戳 → YYYY-MM-DD；0 返回空串。"""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""


def fmt_clock() -> str:
    return datetime.now().strftime("%H:%M:%S")


def excerpt(html: str, limit: int = 80) -> str:
    """HTML → 压平的纯文本摘要（去掉分割线），超长截断。"""
    lines = []
    for line in html_render.plain(html).split("\n"):
        line = line.strip()
        if line and not set(line) <= {"─", "▎", " "}:
            lines.append(line)
    text = " ".join(" ".join(lines).split())
    return text[:limit].rstrip() + "…" if len(text) > limit else text


class PageMixin:
    """页面共用：统一的状态栏和 worker 回主线程的小工具。"""

    def set_status(self, message: str | Text, *, error: bool = False) -> None:
        content = (
            message
            if isinstance(message, Text)
            else Text(message, style="bold red" if error else "dim")
        )
        try:
            self.query_one(f"#{STATUS_ID}", Static).update(content)
        except Exception:
            pass

    def fail(self, message: str) -> None:
        self.set_status(message, error=True)

    def post(self, fn, *args) -> None:
        """worker 线程里回主线程调用。"""
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass


# 底栏快捷键的统一顺序：所有页面都按这个序号排，谁没有就跳过
KEY_ORDER = (
    "escape",
    "enter",
    "space",
    "c",
    "o",
    "t",
    "r",
    "s",
    "q",
    "question_mark",
)
