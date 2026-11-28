"""回车在底栏快捷键区展示。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.config import Config
from zhtui.session import Session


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


def footer_keys(app) -> list[str]:
    from zhtui.ui.shortcuts import ShortcutBar

    return list(app.screen.query_one(ShortcutBar).keys)


def test_home_footer_shows_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            keys = footer_keys(app)
            assert "⏎" in keys, keys

    asyncio.run(go())


def test_reader_footer_has_no_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import Answer, Author, Question
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    question = Question(qid="123", title="问题", answer_count=1)
    answers = [
        Answer(aid="a1", qid="123", author=Author(name="答主"), content_html="<p>正文</p>")
    ]
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, offset=0, limit=10: (question, answers, False),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            keys = footer_keys(app)
            assert "⏎" not in keys, keys
            assert "c" in keys, keys

    asyncio.run(go())


def test_article_footer_has_no_enter(monkeypatch: pytest.MonkeyPatch) -> None:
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

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "正文" in app.screen.query_one("#article-content").content.plain:
                    break
            keys = footer_keys(app)
            assert "⏎" not in keys, keys
            assert "c" in keys, keys

    asyncio.run(go())
