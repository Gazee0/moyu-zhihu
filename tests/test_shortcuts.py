"""底栏快捷键：所有页面按同一套顺序展示。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Answer, Article, Author, Comment, Question
from zhtui.config import Config
from zhtui.session import Session

# 统一的展示顺序（显示名）
CANONICAL = ["esc", "⏎", "space", "c", "o", "t", "r", "s", "q", "?"]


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


def assert_canonical(keys: list[str]) -> None:
    positions = [CANONICAL.index(key) for key in keys if key in CANONICAL]
    assert positions == sorted(positions), keys
    unknown = [key for key in keys if key not in CANONICAL]
    assert not unknown, f"底栏出现了未登记的键: {unknown}"


def make_app(monkeypatch: pytest.MonkeyPatch):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


async def settle(pilot, rounds: int = 60) -> None:
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.02)


def bar_keys(app) -> list[str]:
    from zhtui.ui.shortcuts import ShortcutBar

    return list(app.screen.query_one(ShortcutBar).keys)


def test_home_and_hot_order(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import FeedItem, HotItem

    item = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 1,
                "excerpt": "摘要",
                "content": "<p>正文</p>",
                "author": {"name": "作者"},
                "question": {"id": 1, "title": "标题"},
            }
        }
    )
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [HotItem(qid="1", title="热", heat="1 万热度")])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            assert_canonical(bar_keys(app))
            await pilot.press("3")
            await settle(pilot)
            assert_canonical(bar_keys(app))

    asyncio.run(go())


def test_reader_order_comments_only_with_c(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    question = Question(qid="1", title="问题", answer_count=1)
    answers = [
        Answer(aid="a1", qid="1", author=Author(name="答主"), content_html="<p>正文</p>")
    ]
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (question, answers, False),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("1", "问题"))
            await settle(pilot)
            keys = bar_keys(app)
            assert_canonical(keys)
            # 评论只由 c 触发，回车不参与
            assert "c" in keys
            assert "⏎" not in keys

    asyncio.run(go())


def test_article_and_comments_and_settings_order(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.app import ZhtuiApp
    from zhtui.ui.article import ArticleScreen
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr(
        "zhtui.ui.article.fetch_article",
        lambda client, aid: Article.from_raw(
            {"id": "p1", "title": "文章", "content": "<p>正文</p>", "author": {"name": "作者"}, "created": 1764172800}
        ),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (
            [Comment(cid="c1", author="甲", content_html="<p>评论</p>", votes=1)],
            None,
            1,
        ),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ArticleScreen("p1", "文章"))
            await settle(pilot)
            assert_canonical(bar_keys(app))

            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            await settle(pilot)
            assert_canonical(bar_keys(app))

            app.action_settings()
            await settle(pilot)
            assert_canonical(bar_keys(app))

    asyncio.run(go())


def test_keys_use_theme_accent_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """底栏的键沿用主题 accent 色（原来 Footer 的黄色高亮）。"""
    from zhtui.ui.shortcuts import ShortcutBar

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            bar = app.screen.query_one(ShortcutBar)
            accent = app.current_theme.accent.lower()
            key_spans = [span for span in bar.content.spans if span.style]
            assert key_spans, "键应该带样式"
            for span in key_spans:
                style = str(span.style).lower()
                assert "bold" in style and accent in style, (style, accent)

    asyncio.run(go())


def test_footer_labels_are_short(monkeypatch: pytest.MonkeyPatch) -> None:
    """底栏只写简称（最多 3 个字），完整说明放在帮助里。"""
    from rich.cells import cell_len

    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen
    from zhtui.ui.shortcuts import ShortcutBar

    question = Question(qid="1", title="问题", answer_count=1)
    answers = [
        Answer(aid="a1", qid="1", author=Author(name="答主"), content_html="<p>正文</p>")
    ]
    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (question, answers, False),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("1", "问题"))
            await settle(pilot)
            text = app.screen.query_one(ShortcutBar).content.plain
            # 展开/收起、切换排序、浏览器打开这些长说明只在帮助里出现
            for long_form in ("展开/收起", "切换排序", "浏览器打开"):
                assert long_form not in text, f"底栏不该出现长说明：{long_form}"
            for chunk in text.split("   "):
                key, _, label = chunk.partition(" ")
                assert key, chunk
                assert label, f"底栏每条都应有简称：{chunk!r}"
                assert cell_len(label) <= 6, f"底栏说明最多 3 个字：{chunk!r}"

    asyncio.run(go())


def test_footer_entries_are_clickable(monkeypatch: pytest.MonkeyPatch) -> None:
    """点底栏任意一项都等于按对应的键；设置、刷新、帮助、打开都走通。"""
    from rich.cells import cell_len

    from zhtui.app import HelpScreen, ZhtuiApp
    from zhtui.api.models import FeedItem
    from zhtui.ui.home import HomeScreen
    from zhtui.ui.reader import ReaderScreen
    from zhtui.ui.settings import SettingsScreen
    from zhtui.ui.shortcuts import ShortcutBar

    feed_item = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 1,
                "excerpt": "摘要",
                "content": "<p>正文</p>",
                "author": {"name": "作者"},
                "question": {"id": 1, "title": "标题"},
            }
        }
    )
    calls: list[str | None] = []

    def fetch(client, next_url=None, limit=10):
        calls.append(next_url)
        return ([feed_item], None) if next_url is None else ([], None)

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr("zhtui.ui.home.fetch_recommend", fetch)
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (Question(qid="1", title="问题", answer_count=0), [], False),
    )

    def hit(bar, part: str) -> int:
        """返回某个动作在底栏里的点击列（取命中区中间）。"""
        for start, end, action, _namespace in bar._hits:
            if part in action:
                return (start + end) // 2
        raise AssertionError(f"底栏没有 {part!r}：{bar.content.plain!r}")

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            bar = app.screen.query_one(ShortcutBar)
            text = bar.content.plain
            assert bar.keys, "底栏应该有按键"
            assert len(bar._hits) == len(bar.keys)
            for start, end, action, _namespace in bar._hits:
                assert 0 <= start < end <= cell_len(text), (start, end, text)
                assert action

            # 点 s：进设置页
            await pilot.click(ShortcutBar, offset=(hit(bar, "settings"), 0))
            await settle(pilot)
            assert isinstance(app.screen, SettingsScreen), type(app.screen)

            # 点 esc：返回
            await pilot.press("escape")
            await settle(pilot)
            assert isinstance(app.screen, HomeScreen)

            # 点 r：重新拉推荐
            bar = app.screen.query_one(ShortcutBar)
            before = len(calls)
            await pilot.click(ShortcutBar, offset=(hit(bar, "reload"), 0))
            await settle(pilot)
            assert len(calls) > before, "点刷新应该重新请求"

            # 点 ?：打开帮助
            bar = app.screen.query_one(ShortcutBar)
            await pilot.click(ShortcutBar, offset=(hit(bar, "help"), 0))
            await settle(pilot)
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("escape")
            await settle(pilot)

            # 点 ⏎：打开当前条目的阅读页
            bar = app.screen.query_one(ShortcutBar)
            await pilot.click(ShortcutBar, offset=(hit(bar, "open"), 0))
            await settle(pilot)
            assert isinstance(app.screen, ReaderScreen), type(app.screen)

    asyncio.run(go())
