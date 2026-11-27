"""评论页：回答的一级评论 + 回车展开回复。"""

from __future__ import annotations

from datetime import datetime

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Footer, Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_child_comments, fetch_comments_bulk
from ..api.models import Comment
from ..render import html as html_render
from .textfit import clip_display_lines

BULK_PAGES = 10        # 一次最多拉多少页（每页 20 条）
CONTENT_MAX_LINES = 5
REPLY_MAX_LINES = 2


class CommentsScreen(Screen):
    BINDINGS = [
        ("escape,b", "app.pop_screen", "返回"),
        Binding("enter", "toggle", "展开回复", priority=True),
        Binding("space", "toggle", "展开", priority=True, show=False),
        ("r", "reload", "刷新"),
        Binding("j", "down", "下移", show=False),
        Binding("k", "up", "上移", show=False),
    ]

    def __init__(self, aid: str, title: str = "", author: str = "") -> None:
        super().__init__()
        self.aid = aid
        self.title = title
        self.author = author
        self.comments: list[Comment] = []
        self.replies: dict[str, list[Comment]] = {}
        self.expanded: set[str] = set()
        self.has_more = True
        self.next_offset = 0
        self.busy = False

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="comments-page"):
            yield Static(id="comments-header")
            yield ListView(id="comments")
        yield Static(id="comments-status")
        yield Footer()

    def on_mount(self) -> None:
        self.render_header()
        self.load(0)

    def render_header(self) -> None:
        width = max(20, self.size.width - 4)
        text = Text()
        head = f"评论 · {self.author}" if self.author else "评论"
        text.append(head, style="bold")
        if self.title:
            line = clip_display_lines(html_render.render(escape(self.title)), 1, width)
            text.append("  ")
            text.append_text(line)
        self.query_one("#comments-header", Static).update(text)

    # ---- 数据 ----

    @work(thread=True, group="comments")
    def load(self, offset: int) -> None:
        self.busy = True
        if offset == 0:
            self._post(self.set_status, "加载中…")
        try:
            comments, has_more = fetch_comments_bulk(
                self.app.api, self.aid, start=offset, pages=BULK_PAGES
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
        self._post(self.apply, comments, has_more, offset)

    def apply(self, comments: list[Comment], has_more: bool, offset: int) -> None:
        self.busy = False
        self.has_more = has_more
        keep = self.query_one("#comments", ListView).index or 0
        if offset == 0:
            self.comments = list(comments)
            self.replies.clear()
            self.expanded.clear()
        else:
            self.comments.extend(comments)
        # 接口不支持按赞排序，这里自己排：爱心多的在前
        self.comments.sort(key=lambda c: c.votes, reverse=True)
        self.next_offset = len(self.comments)
        self.fill(select=keep if offset else 0)
        if not self.comments:
            self.set_status("还没有评论")

    # ---- 列表 ----

    def fill(self, select: int | None = None) -> None:
        view = self.query_one("#comments", ListView)
        keep = select if select is not None else (view.index or 0)
        width = max(20, self.size.width - 6)
        view.clear()
        for index, comment in enumerate(self.comments):
            view.append(ListItem(Label(self._comment_text(comment, width))))
        if self.comments:
            view.index = min(keep, len(self.comments) - 1)
        self.update_status()

    def _comment_text(self, comment: Comment, width: int) -> Text:
        text = Text()
        text.append(comment.author, style="bold")
        meta = []
        if comment.votes:
            meta.append(f"▲{comment.votes}")
        when = _fmt_time(comment.created)
        if when:
            meta.append(when)
        if meta:
            text.append("  " + " · ".join(meta), style="dim")
        text.append("\n")

        body = html_render.render(comment.content_html)
        text.append_text(clip_display_lines(body, CONTENT_MAX_LINES, width))

        if comment.cid in self.expanded:
            text.append("\n")
            for position, reply in enumerate(self.replies.get(comment.cid, [])):
                if position:
                    text.append("\n")
                text.append("    ↳ ", style="dim")
                text.append(reply.author, style="bold")
                if reply.votes:
                    text.append(f"  ▲{reply.votes}", style="dim")
                text.append("\n    ")
                reply_body = html_render.render(reply.content_html)
                text.append_text(
                    clip_display_lines(reply_body, REPLY_MAX_LINES, max(10, width - 4))
                )
            text.append("\n回车收起", style="dim")
        else:
            text.append("\n回车看回复", style="dim")
        text.append("\n")
        return text

    def update_status(self) -> None:
        tail = " · 还有更多" if self.has_more else ""
        self.set_status(
            f"{len(self.comments)} 条评论（按赞排序） · 已展开 {len(self.expanded)} 条{tail}"
        )

    def set_status(self, message: str, *, error: bool = False) -> None:
        style = "bold red" if error else "dim"
        self.query_one("#comments-status", Static).update(Text(message, style=style))

    def fail(self, message: str) -> None:
        self.busy = False
        self.set_status(message, error=True)

    # ---- 回复 ----

    @work(thread=True, group="replies")
    def load_replies(self, cid: str, index: int) -> None:
        try:
            replies, _ = fetch_child_comments(self.app.api, cid, limit=20)
        except AuthError:
            self._post(self.app.require_login)
            return
        except (RiskBlocked, ApiError) as exc:
            self._post(self.fail, f"回复加载失败：{exc}")
            return
        self._post(self.apply_replies, cid, replies, index)

    def apply_replies(self, cid: str, replies: list[Comment], index: int) -> None:
        self.replies[cid] = replies
        if replies:
            self.expanded.add(cid)
            self.fill(select=index)
        else:
            self.set_status("这条评论没有回复")

    # ---- 交互 ----

    def action_toggle(self) -> None:
        view = self.query_one("#comments", ListView)
        index = view.index
        if index is None or not (0 <= index < len(self.comments)):
            return
        comment = self.comments[index]
        if comment.cid in self.replies:
            if comment.cid in self.expanded:
                self.expanded.discard(comment.cid)
            else:
                self.expanded.add(comment.cid)
            self.fill(select=index)
        else:
            self.set_status("加载回复…")
            self.load_replies(comment.cid, index)

    def action_reload(self) -> None:
        self.load(0)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        index = event.list_view.index
        if index is not None and index >= len(self.comments) - 1 and self.has_more and not self.busy:
            self.load(self.next_offset)

    def action_down(self) -> None:
        self.query_one("#comments", ListView).action_cursor_down()

    def action_up(self) -> None:
        self.query_one("#comments", ListView).action_cursor_up()

    # ---- worker 线程回主线程 ----

    def _post(self, fn, *args) -> None:
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fmt_time(ts: int) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
