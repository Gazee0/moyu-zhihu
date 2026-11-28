"""文章阅读页：专栏文章（zhuanlan.zhihu.com/p/<id>）的标题、作者与正文。"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_article
from ..api.models import Article, format_count
from ..render import html as html_render
from . import palette
from .avatar import avatar
from .shortcuts import ShortcutBar
from .common import PageMixin, fmt_date
from .comments import CommentsScreen
from .textfit import split_two_lines


class ArticleScreen(PageMixin, Screen):
    BINDINGS = [
        ("escape", "app.pop_screen", "返回"),
        Binding("enter", "comments", "评论", priority=True, key_display="⏎"),
        ("o", "open_browser", "浏览器打开"),
        ("c", "comments", "评论"),
        ("r", "reload", "刷新"),
        Binding("R", "reload", show=False),
        ("space", "page_down", "翻页"),
        Binding("down", "scroll_down", show=False),
        Binding("up", "scroll_up", show=False),
        Binding("g", "top", show=False),
        Binding("G", "bottom", show=False),
    ]

    def __init__(self, article_id: str, title: str = "") -> None:
        super().__init__()
        self.article_id = article_id
        self.title_hint = title
        self.article: Article | None = None

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="article"):
            yield Static(id="article-header")
            with VerticalScroll(id="article-body"):
                yield Static(id="article-content")
        yield Static("", classes="gap")
        yield Static(id="statusbar")
        yield ShortcutBar()

    def on_mount(self) -> None:
        self.render_header()
        self.set_status("加载中…")
        self.load()

    # ---- 数据 ----

    @work(thread=True, group="article")
    def load(self) -> None:
        try:
            article = fetch_article(self.app.api, self.article_id)
        except AuthError:
            self.post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self.post(self.fail, f"触发了知乎风控：{exc}")
            return
        except ApiError as exc:
            self.post(self.fail, f"加载失败：{exc}")
            return
        if article is None:
            self.post(self.fail, "加载失败：文章没有返回内容")
            return
        self.post(self.apply, article)

    def apply(self, article: Article) -> None:
        self.article = article
        self.render_header()
        self.render_body()
        self.query_one("#article-body", VerticalScroll).scroll_home(animate=False)
        self.set_status(self._meta_line())

    def render_header(self) -> None:
        article = self.article
        title = (article.title if article else "") or self.title_hint or "(无标题)"
        width = max(20, self.size.width - 4)

        text = Text()
        first, second = split_two_lines(title, width)
        text.append(first, style=f"bold {palette.title(self.app)}")
        if second:
            text.append("\n" + second, style=f"bold {palette.title(self.app)}")

        author = article.author.name if article else ""
        if author:
            text.append("\n")
            text.append_text(avatar(author))
            text.append(author, style=f"bold {palette.name(self.app)}")
            if article.author.headline:
                text.append("  " + article.author.headline, style=palette.body(self.app))

        self.query_one("#article-header", Static).update(text)

    def render_body(self) -> None:
        article = self.article
        if article is None or not article.content_html:
            self.query_one("#article-content", Static).update(
                Text("(这篇没有正文)", style="dim")
            )
            return
        body = html_render.render(article.content_html, emphasize=False, compact=True)
        body.stylize(palette.body(self.app))
        self.query_one("#article-content", Static).update(body)

    def _meta_line(self) -> str:
        article = self.article
        if article is None:
            return "加载中…"
        parts = [
            f"▲{format_count(article.votes)}",
            f"收藏{format_count(article.favlists)}",
            f"评论{format_count(article.comments)}",
        ]
        # 网页上显示的是「编辑于 XXXX-XX-XX」，即 updated；没编辑过才退回发布时间
        if article.updated:
            parts.append("编辑于 " + fmt_date(article.updated))
        elif article.created:
            parts.append("发布于 " + fmt_date(article.created))
        return "  ".join(parts) if parts else "可滚动阅读"

    # ---- 交互 ----


    def _body(self) -> VerticalScroll:
        return self.query_one("#article-body", VerticalScroll)

    def _scroll_by(self, delta: int) -> None:
        body = self._body()
        body.scroll_to(y=max(0, body.scroll_y + delta), animate=False)

    def action_scroll_down(self) -> None:
        self._scroll_by(1)

    def action_scroll_up(self) -> None:
        self._scroll_by(-1)

    def action_page_down(self) -> None:
        self._scroll_by(max(1, self._body().size.height - 2))

    def action_top(self) -> None:
        self._body().scroll_home(animate=False)

    def action_bottom(self) -> None:
        self._body().scroll_end(animate=False)

    def action_comments(self) -> None:
        """文章评论（和回答评论同一套 v5 接口，只是挂在 articles 下）。"""
        article = self.article
        if article is None:
            self.set_status("文章还没加载完")
            return
        excerpt = " ".join(html_render.plain(article.content_html).split())[:80]
        self.app.push_screen(
            CommentsScreen(
                article.article_id,
                article.title or self.title_hint,
                article.author.name,
                excerpt,
                kind="article",
            )
        )

    def action_reload(self) -> None:
        self.set_status("加载中…")
        self.load()

    def action_open_browser(self) -> None:
        url = self.article.url if self.article else f"https://zhuanlan.zhihu.com/p/{self.article_id}"
        self.app.open_url(url)

    # ---- worker 线程回主线程 ----

