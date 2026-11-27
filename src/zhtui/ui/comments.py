"""评论页：回答的一级评论（按爱心排序）+ 回车展开回复。

数据全部走 v5 接口：
- 根评论：`/comment_v5/answers/{aid}/root_comment`，带 like_count、child_comment_count
- 回复：`/comment_v5/comment/{cid}/child_comment`，带 reply_comment_id（回复给谁）
两者分页都用游标（`paging.next`）。
"""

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
from .avatar import avatar
from .textfit import clip_display_lines

BULK_PAGES = 10        # 一次最多拉 10 页（每页 10 条）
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
        self.cursor: str | None = None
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
        self.load()

    def render_header(self) -> None:
        width = max(20, self.size.width - 4)
        text = Text()
        text.append("评论 ", style="bold")
        if self.author:
            text.append_text(avatar(self.author))
            text.append(self.author, style="bold")
        if self.title:
            text.append("  ")
            text.append_text(clip_display_lines(html_render.render(_escape(self.title)), 1, width))
        self.query_one("#comments-header", Static).update(text)

    # ---- 数据 ----

    @work(thread=True, group="comments")
    def load(self) -> None:
        self.busy = True
        if not self.comments:
            self._post(self.set_status, "加载中…")
        try:
            comments, cursor, _total = fetch_comments_bulk(
                self.app.api, self.aid, pages=BULK_PAGES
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
        self._post(self.apply, comments, cursor)

    def apply(self, comments: list[Comment], cursor: str | None) -> None:
        self.busy = False
        self.cursor = cursor
        self.comments = list(comments)
        self.replies.clear()
        self.expanded.clear()
        # 接口按热度排，这里按爱心（点赞）从多到少再排一次
        self.comments.sort(key=lambda c: c.votes, reverse=True)
        self.fill(select=0)
        if not self.comments:
            self.set_status("还没有评论")

    def fill(self, select: int | None = None) -> None:
        view = self.query_one("#comments", ListView)
        keep = select if select is not None else (view.index or 0)
        width = max(20, self.size.width - 6)
        view.clear()
        for comment in self.comments:
            view.append(ListItem(Label(self._comment_text(comment, width))))
        if self.comments:
            view.index = min(max(0, keep), len(self.comments) - 1)
        self.update_status()

    def _comment_text(self, comment: Comment, width: int) -> Text:
        text = Text()
        text.append_text(avatar(comment.author))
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
            names = {comment.cid: comment.author}
            replies = self.replies.get(comment.cid, [])
            for reply in replies:
                names.setdefault(reply.cid, reply.author)
            for position, reply in enumerate(replies):
                if position:
                    text.append("\n")
                text.append("    ↳ ", style="dim")
                text.append_text(avatar(reply.author))
                text.append(reply.author, style="bold")
                target = names.get(reply.reply_to_id, "") or reply.reply_to
                if target and target != reply.author:
                    text.append(f" ▸ {target}", style="dim")
                if reply.votes:
                    text.append(f"  ▲{reply.votes}", style="dim")
                text.append("\n    ")
                reply_body = html_render.render(reply.content_html)
                text.append_text(
                    clip_display_lines(reply_body, REPLY_MAX_LINES, max(10, width - 4))
                )
            text.append("\n回车收起", style="dim")
        elif comment.child_count > 0:
            text.append(f"\n{comment.child_count} 条回复 · 回车展开", style="dim")
        text.append("\n")
        return text

    def update_status(self) -> None:
        tail = " · 还有更多" if self.cursor else ""
        self.set_status(f"{len(self.comments)} 条评论（按赞排序） · 已展开 {len(self.expanded)} 条{tail}")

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
            replies, _cursor, _total = fetch_child_comments(self.app.api, cid, limit=20)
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
        elif comment.child_count > 0:
            self.set_status("加载回复…")
            self.load_replies(comment.cid, index)
        else:
            self.set_status("这条评论没有回复")

    def action_reload(self) -> None:
        self.comments.clear()
        self.load()

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        index = event.list_view.index
        if index is not None and index >= len(self.comments) - 1 and self.cursor and not self.busy:
            self.busy = True
            self.set_status("加载更多评论…")
            self.load_more()

    @work(thread=True, group="more")
    def load_more(self) -> None:
        cursor = self.cursor
        if not cursor:
            return
        try:
            from ..api.endpoints import fetch_comments

            batch, next_cursor, _ = fetch_comments(self.app.api, self.aid, cursor=cursor)
        except (AuthError, RiskBlocked, ApiError) as exc:
            self._post(self.fail, f"加载更多失败：{exc}")
            return
        self._post(self.append_more, batch, next_cursor)

    def append_more(self, batch: list[Comment], cursor: str | None) -> None:
        self.busy = False
        self.cursor = cursor
        known = {c.cid for c in self.comments}
        self.comments.extend([c for c in batch if c.cid not in known])
        self.comments.sort(key=lambda c: c.votes, reverse=True)
        self.fill()
        if not batch:
            self.set_status("没有更多评论了")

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


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fmt_time(ts: int) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
