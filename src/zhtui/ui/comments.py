"""评论页：回答的一级评论（按爱心排序）+ 回车展开回复。

数据全部走 v5 接口：
- 根评论：`/comment_v5/answers/{aid}/root_comment`，带 like_count、child_comment_count
- 回复：`/comment_v5/comment/{cid}/child_comment`，带 reply_comment_id（回复给谁）
两者分页都用游标（`paging.next`）。
"""

from __future__ import annotations

from html import escape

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
from .common import PageMixin, fmt_date
from . import palette
from .textfit import clip_display_lines

BULK_PAGES = 5         # 一次最多拉 5 页（每页 20 条，和网页一致）
CONTENT_MAX_LINES = 5
REPLY_MAX_LINES = 2


class CommentsScreen(PageMixin, Screen):
    BINDINGS = [
        ("escape", "app.pop_screen", "返回"),
        Binding("enter", "toggle", "展开/收起", priority=True),
        Binding("space", "toggle", "展开", priority=True, show=False),
        ("r", "reload", "刷新"),
        Binding("R", "reload", show=False),
        ("n", "more", "更多回复"),
        ("t", "toggle_order", "切换排序"),
        ("o", "open_browser", "浏览器打开"),
    ]

    def __init__(
        self,
        aid: str,
        title: str = "",
        author: str = "",
        excerpt: str = "",
        kind: str = "answer",
    ) -> None:
        super().__init__()
        self.aid = aid
        # answer → /comment_v5/answers/{id}/…，article → /comment_v5/articles/{id}/…
        self.kind = kind
        self.title = title
        self.author = author
        self.excerpt = excerpt
        self.comments: list[Comment] = []
        self.replies: dict[str, list[Comment]] = {}
        self.reply_cursor: dict[str, str | None] = {}
        self.expanded: set[str] = set()
        self.cursor: str | None = None
        self.order_by = "score"   # score=默认（热度），ts=最新
        self.total = 0
        self.busy = False

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="comments-page"):
            yield Static(id="comments-header")
            yield ListView(id="comments")
        yield Static("", classes="gap")
        yield Static(id="statusbar")
        yield Footer()

    def on_mount(self) -> None:
        self.render_header()
        self.load()

    def render_header(self) -> None:
        """第一行问题标题，第二行「答主 + 原回答摘要」，下面才是评论列表。"""
        width = max(20, self.size.width - 4)
        text = Text()

        title = clip_display_lines(html_render.render(escape(self.title or "(无标题)")), 1, width)
        text.append_text(title)
        text.stylize(f"bold {palette.title(self.app)}", 0, len(text))

        second = Text()
        if self.author:
            second.append_text(avatar(self.author))
            second.append(self.author, style=f"bold {palette.name(self.app)}")
        if self.excerpt:
            second.append("  ")
            second.append(self.excerpt, style=palette.body(self.app))
        if second.plain.strip():
            text.append("\n")
            text.append_text(clip_display_lines(second, 1, width))

        self.query_one("#comments-header", Static).update(text)

    # ---- 数据 ----

    @work(thread=True, group="comments")
    def load(self) -> None:
        self.busy = True
        if not self.comments:
            self.post(self.set_status, "加载中…")
        try:
            comments, cursor, total = fetch_comments_bulk(
                self.app.api,
                self.aid,
                pages=BULK_PAGES,
                kind=self.kind,
                order_by=self.order_by,
            )
        except AuthError:
            self.post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self.post(self.fail, f"触发了知乎风控：{exc}")
            return
        except ApiError as exc:
            self.post(self.fail, f"加载失败：{exc}")
            return
        self.post(self.apply, comments, cursor, total)

    def apply(self, comments: list[Comment], cursor: str | None, total: int = 0) -> None:
        self.busy = False
        self.cursor = cursor
        self.total = total
        # 同一页里偶尔会重复出现同一条评论，按 id 去重
        seen: set[str] = set()
        self.comments = []
        for comment in comments:
            if comment.cid in seen:
                continue
            seen.add(comment.cid)
            self.comments.append(comment)
        self.replies.clear()
        self.expanded.clear()
        # 顺序交给接口（order_by=score，和网页一致），这里不再按点赞重排
        self.fill(select=0)
        # 切换排序 / 重新加载后回到第一条并滚到顶部
        self.query_one("#comments", ListView).scroll_home(animate=False)
        if not self.comments:
            self.set_status("还没有评论")

    def fill(self, select: int | None = None) -> None:
        view = self.query_one("#comments", ListView)
        keep = select if select is not None else (view.index or 0)
        width = max(20, self.size.width - 7)
        view.clear()
        for comment in self.comments:
            view.append(ListItem(Label(self._comment_text(comment, width))))
        if self.comments:
            view.index = min(max(0, keep), len(self.comments) - 1)
        self.update_status()

    def _comment_text(self, comment: Comment, width: int) -> Text:
        name, muted = palette.name(self.app), palette.body(self.app)
        text = Text()
        # 行首直接是头像/作者，不再用三角标「有没有回复」：meta 里已经有「N 条回复」
        text.append_text(avatar(comment.author))
        text.append(comment.author, style=f"bold {name}")
        meta = []
        if comment.votes:
            meta.append(f"▲{comment.votes}")
        when = fmt_date(comment.created)
        if when:
            meta.append(when)
        if comment.child_count > 0:
            meta.append(f"{comment.child_count} 条回复")
        if meta:
            text.append("  " + "  ".join(meta), style=muted)
        if comment.child_count > 0:
            expanded = comment.cid in self.expanded
            text.append("  " + ("▾" if expanded else "▸"), style=muted)
        text.append("\n")

        body = html_render.render(comment.content_html, emphasize=False)
        start = len(text)
        text.append_text(clip_display_lines(body, CONTENT_MAX_LINES, width))
        # 正文不抢眼：只有用户名是高亮的
        text.stylize(muted, start, len(text))

        if comment.cid in self.expanded:
            replies = self.replies.get(comment.cid, [])
            names = {comment.cid: comment.author}
            for reply in replies:
                names.setdefault(reply.cid, reply.author)
            for reply in replies:
                text.append("\n\n")           # 回复之间留白，别糊成一团
                text.append("    ↳ ", style=muted)
                text.append_text(avatar(reply.author))
                text.append(reply.author, style=f"bold {name}")
                # 直接回楼主是默认行为，不重复写「@楼主」；回复其他人时才标出
                target = names.get(reply.reply_to_id, "") or reply.reply_to
                if target and target != reply.author and reply.reply_to_id != comment.cid:
                    text.append(f" @{target}", style=muted)
                if reply.votes:
                    text.append(f"  ▲{reply.votes}", style=muted)
                text.append("\n      ", style="")
                reply_body = html_render.render(reply.content_html, emphasize=False)
                start = len(text)
                text.append_text(
                    clip_display_lines(reply_body, REPLY_MAX_LINES, max(10, width - 8))
                )
                text.stylize(muted, start, len(text))
            remaining = comment.child_count - len(replies)
            if remaining > 0:
                more = "  n 加载" if self.reply_cursor.get(comment.cid) else ""
                text.append(f"\n\n    还有 {remaining} 条回复{more}", style=muted)
        # 评论之间的空行交给 CSS 的 margin，选中竖线只包住内容
        return text

    def update_status(self) -> None:
        # total 是接口给的全部评论数（根评论 + 回复），比已加载的根评论多
        count = self.total or len(self.comments)
        mode = "最新" if self.order_by == "ts" else "默认"
        tail = "  还有更多" if self.cursor else ""
        self.set_status(f"{count} 条评论  排序：{mode}{tail}")

    def action_open_browser(self) -> None:
        """o：在浏览器里打开这条内容。"""
        if self.kind == "article":
            url = f"https://zhuanlan.zhihu.com/p/{self.aid}"
        elif self.kind == "question":
            url = f"https://www.zhihu.com/question/{self.aid}"
        else:
            url = f"https://www.zhihu.com/answer/{self.aid}"
        self.app.open_url(url)

    def action_toggle_order(self) -> None:
        """t：默认（热度）↔ 最新，重新拉一遍。"""
        self.order_by = "ts" if self.order_by == "score" else "score"
        self.comments = []
        self.replies.clear()
        self.expanded.clear()
        self.cursor = None
        self.load()


    def fail(self, message: str) -> None:
        self.busy = False
        self.set_status(message, error=True)

    # ---- 回复 ----

    @work(thread=True, group="replies")
    def load_replies(self, cid: str, index: int) -> None:
        try:
            replies, _cursor, _total = fetch_child_comments(self.app.api, cid, limit=20)
        except AuthError:
            self.post(self.app.require_login)
            return
        except (RiskBlocked, ApiError) as exc:
            self.post(self.fail, f"回复加载失败：{exc}")
            return
        self.post(self.apply_replies, cid, replies, _cursor, index)

    def update_comment_row(self, index: int) -> None:
        view = self.query_one("#comments", ListView)
        if not (0 <= index < len(view.children)):
            return
        width = max(20, self.size.width - 7)
        item = view.children[index]
        item.query_one("Label").update(self._comment_text(self.comments[index], width))
        item.refresh(layout=True)
        self.update_status()

    def apply_replies(
        self, cid: str, replies: list[Comment], cursor: str | None, index: int
    ) -> None:
        self.replies[cid] = replies
        self.reply_cursor[cid] = cursor
        if replies:
            self.expanded.add(cid)
            self.update_comment_row(index)
        else:
            self.set_status("这条评论没有回复")

    def action_more(self) -> None:
        """加载当前展开评论的更多回复。"""
        view = self.query_one("#comments", ListView)
        index = view.index
        if index is None or not (0 <= index < len(self.comments)):
            return
        comment = self.comments[index]
        if comment.cid not in self.expanded:
            self.set_status("先回车展开这条评论的回复")
            return
        cursor = self.reply_cursor.get(comment.cid)
        if not cursor:
            self.set_status("没有更多回复了")
            return
        self.set_status("加载中…")
        self.load_more_replies(comment.cid, index)

    @work(thread=True, group="replies")
    def load_more_replies(self, cid: str, index: int) -> None:
        cursor = self.reply_cursor.get(cid)
        try:
            replies, next_cursor, _ = fetch_child_comments(
                self.app.api, cid, limit=20, cursor=cursor
            )
        except (AuthError, RiskBlocked, ApiError) as exc:
            self.post(self.fail, f"回复加载失败：{exc}")
            return
        self.post(self.apply_more_replies, cid, replies, next_cursor, index)

    def apply_more_replies(
        self, cid: str, replies: list[Comment], cursor: str | None, index: int
    ) -> None:
        self.replies.setdefault(cid, []).extend(replies)
        self.reply_cursor[cid] = cursor
        self.update_comment_row(index)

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
            self.update_comment_row(index)
        elif comment.child_count > 0:
            self.set_status("加载中…")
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
            self.set_status("加载中…")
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
            self.post(self.fail, f"加载更多失败：{exc}")
            return
        self.post(self.append_more, batch, next_cursor)

    def append_more(self, batch: list[Comment], cursor: str | None) -> None:
        self.busy = False
        self.cursor = cursor
        known = {c.cid for c in self.comments}
        self.comments.extend([c for c in batch if c.cid not in known])
        self.fill()
        if not batch:
            self.set_status("没有更多评论了")

    # ---- worker 线程回主线程 ----
