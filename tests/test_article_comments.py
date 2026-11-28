"""文章评论：接口路径、页面跳转。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Article
from zhtui.config import Config
from zhtui.session import Session

RAW = {
    "id": "p1",
    "title": "文章标题在这里",
    "content": "<p>文章正文开头，用来当评论页的摘要。</p>",
    "author": {"name": "作者甲"},
    "voteup_count": 42,
    "comment_count": 3,
    "created_time": 1764172800,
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


def test_article_comments_url_uses_articles(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api import endpoints

    seen: list[str] = []

    class Client:
        def get(self, url, params=None, headers=None):
            seen.append(url)
            return {"data": [{"id": "c1", "content": "<p>评论</p>"}], "counts": {"total_counts": 1}}

    comments, _cursor, total = endpoints.fetch_comments_bulk(Client(), "p1", kind="article")
    assert seen and "/comment_v5/articles/p1/root_comment" in seen[0]
    assert total == 1
    assert comments and comments[0].cid == "c1"


def test_answer_comments_url_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api import endpoints

    seen: list[str] = []

    class Client:
        def get(self, url, params=None, headers=None):
            seen.append(url)
            return {"data": [], "counts": {"total_counts": 0}}

    endpoints.fetch_comments_bulk(Client(), "a1")
    assert "/comment_v5/answers/a1/root_comment" in seen[0]


def test_article_screen_opens_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    from textual.screen import Screen

    from zhtui.app import ZhtuiApp
    from zhtui.ui.article import ArticleScreen

    captured: dict = {}

    class FakeComments(Screen):
        def __init__(self, aid, title="", author="", excerpt="", kind="answer") -> None:
            super().__init__()
            captured.update(aid=aid, title=title, author=author, excerpt=excerpt, kind=kind)

    monkeypatch.setattr("zhtui.ui.article.CommentsScreen", FakeComments)
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.article.fetch_article", lambda client, aid: Article.from_raw(RAW))
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(90, 30)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章标题"))
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if "文章正文开头" in app.screen.query_one("#article-content").content.plain:
                        break
                except Exception:
                    continue
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()

    asyncio.run(go())
    assert captured["aid"] == "p1"
    assert captured["kind"] == "article"
    assert captured["author"] == "作者甲"
    assert "文章正文开头" in captured["excerpt"]
