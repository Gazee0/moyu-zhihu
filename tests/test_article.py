"""文章阅读页：接口解析、渲染、滚动、从推荐进入。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Article, FeedItem
from zhtui.config import Config
from zhtui.session import Session

LONG_BODY = "<p>" + "这是一段文章的正文内容，用来测试滚动。" * 120 + "</p>"
RAW = {
    "id": "p1",
    "title": "文章标题在这里",
    "content": LONG_BODY,
    "author": {"name": "作者甲", "headline": "互联网从业者"},
    "voteup_count": 42,
    "comment_count": 7,
    "created_time": 1764172800,
    "updated": 1764259200,
}


class FakeClient:
    cookies = {"z_c0": "1"}

    def __init__(self, cookies=None, **_kwargs) -> None:
        self.cookies = dict(cookies or {})

    def fill_missing_cookies(self) -> None:
        pass

    def get(self, *_args, **_kwargs):
        return {}

    def close(self) -> None:
        pass


def test_fetch_article_parses_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api import endpoints

    class Client:
        def get(self, url, params=None, headers=None):
            # 专栏自己的接口（/api/v4/articles 对网页 cookie 是 403）
            assert url.endswith("/api/articles/p1"), url
            return RAW

    article = endpoints.fetch_article(Client(), "p1")
    assert article is not None
    assert article.article_id == "p1"
    assert article.title == "文章标题在这里"
    assert article.author.name == "作者甲"
    assert article.votes == 42 and article.comments == 7
    assert article.url.endswith("/p/p1")
    assert "文章的正文内容" in article.content_html


def test_article_renders_and_scrolls(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.app import ZhtuiApp
    from zhtui.ui.article import ArticleScreen

    article = Article.from_raw(RAW)
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.article.fetch_article", lambda client, aid: article)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(90, 30)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章标题"))
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if "文章的正文内容" in app.screen.query_one("#article-content").content.plain:
                        break
                except Exception:
                    continue
            await pilot.pause()

            status = app.screen.query_one("#statusbar").content.plain
            assert "编辑于 2025-11-28" in status, status

            header = app.screen.query_one("#article-header").content.plain
            assert "文章标题在这里" in header
            assert "作者甲" in header
            body = app.screen.query_one("#article-content").content.plain
            assert "文章的正文内容" in body

            # 标题/作者区和正文之间有一条分隔线
            border = app.screen.query_one("#article-header").styles.border
            assert border.bottom[0] == "solid"

            before = app.screen.query_one("#article-body").scroll_y
            await pilot.press("down")
            await pilot.pause()
            assert app.screen.query_one("#article-body").scroll_y == before + 1

            await pilot.press("space")
            await pilot.pause()
            assert app.screen.query_one("#article-body").scroll_y > before + 1

    asyncio.run(go())


def test_home_enter_opens_article_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    from textual.screen import Screen

    from zhtui.app import ZhtuiApp

    captured: dict = {}

    class FakeArticleScreen(Screen):
        def __init__(self, article_id, title="") -> None:
            super().__init__()
            captured.update(article_id=article_id, title=title)

    monkeypatch.setattr("zhtui.ui.home.ArticleScreen", FakeArticleScreen)
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    item = FeedItem.from_raw(
        {
            "target": {
                "type": "article",
                "id": 987,
                "title": "一篇专栏文章",
                "excerpt": "摘要",
                "content": "<p>正文</p>",
                "author": {"name": "作者乙"},
            }
        }
    )
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if view.children:
                    break
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

    asyncio.run(go())
    assert captured["article_id"] == "987"
    assert captured["title"] == "一篇专栏文章"


def test_article_accepts_created_field() -> None:
    """专栏接口给的时间字段是 created，不是 created_time。"""
    from zhtui.api.models import Article

    article = Article.from_raw({"id": 5, "title": "t", "created": 1764172800})
    assert article is not None and article.created == 1764172800


def test_article_status_shows_zero_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """文章页状态栏：赞/评论为 0 也显示。"""
    from zhtui.api.models import Article
    from zhtui.app import ZhtuiApp
    from zhtui.ui.article import ArticleScreen

    raw = {
        "id": "p1",
        "title": "文章",
        "content": "<p>正文</p>",
        "author": {"name": "作者"},
        "created": 1764172800,
    }
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.article.fetch_article", lambda client, aid: Article.from_raw(raw))
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(90, 26)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章"))
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "正文" in app.screen.query_one("#article-content").content.plain:
                    break
            await pilot.pause()
            status = app.screen.query_one("#statusbar").content.plain
            assert "▲0" in status and "收藏0" in status and "评论0" in status, status

    asyncio.run(go())


def test_article_enter_opens_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    """文章页回车 = 进入文章评论。"""
    from zhtui.api.models import Article
    from zhtui.app import ZhtuiApp
    from zhtui.ui.article import ArticleScreen
    from zhtui.ui.comments import CommentsScreen

    raw = {
        "id": "p1",
        "title": "文章",
        "content": "<p>正文</p>",
        "author": {"name": "作者"},
        "created": 1764172800,
    }
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.article.fetch_article", lambda client, aid: Article.from_raw(raw))
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([], None, 0),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(90, 26)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章"))
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "正文" in app.screen.query_one("#article-content").content.plain:
                    break
            await pilot.press("enter")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if isinstance(app.screen, CommentsScreen):
                    break
            assert isinstance(app.screen, CommentsScreen), type(app.screen).__name__
            assert app.screen.kind == "article"

    asyncio.run(go())
