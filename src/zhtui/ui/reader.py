"""阅读页：上方问题区（标题 + 描述），下方回答列表，默认收起、空格展开。"""

from __future__ import annotations

import math
from datetime import datetime

from rich.cells import cell_len
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Footer, Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_answers
from ..api.models import Answer, Question
from ..render import html as html_render
from .textfit import split_two_lines

QUESTION_MAX_LINES = 2   # 问题描述最多显示几行（问题区要小）
EXCERPT_CHARS = 80       # 收起时回答摘要字数
PAGE_SIZE = 10


class ReaderScreen(Screen):
    BINDINGS = [
        ("escape,b", "app.pop_screen", "返回"),
        ("space", "toggle", "展开/收起"),
        ("enter", "open_browser", "浏览器"),
        ("o", "open_browser", "打开"),
        ("r", "reload", "刷新"),
        ("c", "comments", "评论"),
        Binding("j", "down", "下移", show=False),
        Binding("k", "up", "上移", show=False),
    ]

    def __init__(self, qid: str, title: str = "") -> None:
        super().__init__()
        self.qid = qid
        self.title_hint = title
        self.question = Question(qid=qid, title=title)
        self.answers: list[Answer] = []
        self.expanded: set[str] = set()
        self.has_more = True
        self.busy = False

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="reader"):
            yield Static(id="question-panel")
            yield ListView(id="answers")
        yield Static(id="reader-status")
        yield Footer()

    def on_mount(self) -> None:
        self.load_answers(0)

    # ---- 数据 ----

    @work(thread=True, group="answers")
    def load_answers(self, offset: int) -> None:
        self.busy = True
        if offset == 0:
            self._post(self.set_status, "加载中…")
        try:
            question, answers, has_more = fetch_answers(
                self.app.api, self.qid, offset=offset, limit=PAGE_SIZE
            )
        except AuthError:
            self._post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self._post(self.fail, f"触发了知乎风控：{exc}")
            return
        except ApiError as exc:
            self._post(self.fail, f"加载失败：{exc}")
            return
        self._post(self.apply, question, answers, has_more, offset)

    def apply(
        self,
        question: Question,
        answers: list[Answer],
        has_more: bool,
        offset: int,
    ) -> None:
        self.busy = False
        if question.title:
            self.question = question
        elif not self.question.title:
            self.question.title = self.title_hint or "(无标题)"
        self.has_more = has_more

        keep = self.query_one("#answers", ListView).index or 0
        if offset == 0:
            self.answers = list(answers)
        else:
            self.answers.extend(answers)

        self.render_question()
        self.fill_answers(select=keep if offset else 0)
        if not self.answers:
            self.set_status("这个问题还没有回答")

    # ---- 问题区 ----

    def render_question(self) -> None:
        q = self.question
        width = max(20, self.size.width - 4)

        text = Text()
        first, second = split_two_lines(q.title or "(无标题)", width)
        text.append(first, style="bold")
        if second:
            text.append("\n" + second, style="bold")

        meta = []
        if q.answer_count:
            meta.append(f"{q.answer_count} 回答")
        if q.follower_count:
            meta.append(f"{q.follower_count} 关注")
        if meta:
            text.append("\n" + " · ".join(meta), style="dim")

        if q.detail_html:
            detail = html_render.render(q.detail_html)
            detail = _clip_lines(detail, QUESTION_MAX_LINES, width)
            if detail.plain.strip():
                text.append("\n")
                text.append_text(detail)

        self.query_one("#question-panel", Static).update(text)

    # ---- 回答列表 ----

    def fill_answers(self, select: int | None = None) -> None:
        view = self.query_one("#answers", ListView)
        keep = select if select is not None else (view.index or 0)
        width = max(20, self.size.width - 4)
        view.clear()
        for index, answer in enumerate(self.answers):
            view.append(ListItem(Label(self._answer_text(index, answer, width))))
        if self.answers:
            view.index = min(keep, len(self.answers) - 1)
        self.update_status()

    def _answer_text(self, index: int, answer: Answer, width: int) -> Text:
        text = Text()
        text.append(f"{index + 1}. ", style="dim")
        text.append(answer.author.name, style="bold")
        meta = []
        if answer.votes:
            meta.append(f"▲{answer.votes}")
        if answer.comments:
            meta.append(f"{answer.comments} 评论")
        when = _fmt_time(answer.created)
        if when:
            meta.append(when)
        if meta:
            text.append("  " + " · ".join(meta), style="dim")
        text.append("\n")

        expanded = answer.aid in self.expanded
        if expanded:
            text.append_text(html_render.render(answer.content_html))
            text.append("\n\n空格收起", style="dim")
        else:
            excerpt = _excerpt(answer.content_html)
            if len(excerpt) > EXCERPT_CHARS:
                excerpt = excerpt[:EXCERPT_CHARS].rstrip() + "…"
            text.append(excerpt or "(空)", style="dim")
            text.append("\n空格展开", style="dim")
        text.append("\n")  # 条目之间留空行，视觉上分得开
        return text

    def update_status(self) -> None:
        expanded = len(self.expanded)
        tail = " · 还有更多回答" if self.has_more else ""
        self.set_status(
            f"{len(self.answers)} 个回答 · 已展开 {expanded} 个{tail}"
        )

    def set_status(self, message: str, *, error: bool = False) -> None:
        style = "bold red" if error else "dim"
        self.query_one("#reader-status", Static).update(Text(message, style=style))

    def fail(self, message: str) -> None:
        self.busy = False
        self.set_status(message, error=True)

    # ---- 交互 ----

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        index = event.list_view.index
        if index is not None and index >= len(self.answers) - 1 and self.has_more and not self.busy:
            self.load_answers(len(self.answers))

    def action_toggle(self) -> None:
        view = self.query_one("#answers", ListView)
        index = view.index
        if index is None or not (0 <= index < len(self.answers)):
            return
        answer = self.answers[index]
        if answer.aid in self.expanded:
            self.expanded.discard(answer.aid)
        else:
            self.expanded.add(answer.aid)
        self.fill_answers(select=index)

    def action_reload(self) -> None:
        self.expanded.clear()
        self.has_more = True
        self.load_answers(0)

    def action_open_browser(self) -> None:
        view = self.query_one("#answers", ListView)
        index = view.index or 0
        if 0 <= index < len(self.answers):
            self.app.open_url(f"https://www.zhihu.com/question/{self.qid}/answer/{self.answers[index].aid}")
        else:
            self.app.open_url(f"https://www.zhihu.com/question/{self.qid}")

    def action_comments(self) -> None:
        self.set_status("评论页在 B6 接入")

    def action_down(self) -> None:
        self.query_one("#answers", ListView).action_cursor_down()

    def action_up(self) -> None:
        self.query_one("#answers", ListView).action_cursor_up()

    # ---- worker 线程回主线程 ----

    def _post(self, fn, *args) -> None:
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass


def _clip_lines(text: Text, max_lines: int, width: int) -> Text:
    """把富文本裁到最多 max_lines 个**显示行**（会考虑自动换行），保留样式。"""
    out = Text()
    used = 0
    truncated = False
    for line in text.split("\n"):
        span = max(1, math.ceil(cell_len(line.plain) / width)) if line.plain else 1
        if used + span > max_lines:
            remaining = max_lines - used
            if remaining > 0:
                budget = remaining * width - 1
                part = Text()
                part.append_text(line)
                part.truncate(budget, overflow="ellipsis")
                if out.plain:
                    out.append("\n")
                out.append_text(part)
                truncated = True
            break
        if out.plain:
            out.append("\n")
        out.append_text(line)
        used += span
    if truncated and out.plain and not out.plain.rstrip().endswith("…"):
        out.append("…", style="dim")
    return out


def _excerpt(html: str, limit: int = EXCERPT_CHARS) -> str:
    """取纯文本摘要：去掉分割线之类的装饰行，压平空白。"""
    lines = []
    for line in html_render.plain(html).split("\n"):
        line = line.strip()
        if not line:
            continue
        if set(line) <= {"─", "▎", " "}:  # <hr> 之类
            continue
        lines.append(line)
    text = " ".join(" ".join(lines).split())
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def _fmt_time(ts: int) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
