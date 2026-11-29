"""推荐流：解析、翻页去重、切换标签、进入阅读。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import FeedItem
from zhtui.config import Config
from zhtui.session import Session

ANSWER_RAW = {
    "target": {
        "type": "answer",
        "id": 111,
        "excerpt": "回答摘要内容",
        "voteup_count": 1025,
        "comment_count": 7,
        "created_time": 1764172800,
        "thumbnail": "https://picx.zhimg.com/x.jpg",
        "author": {"name": "大米小米"},
        "question": {"id": 222, "title": "如果有机会移民，你会去哪里？"},
    }
}

ARTICLE_RAW = {
    "target": {
        "type": "article",
        "id": 333,
        "title": "一篇文章的标题",
        "excerpt": "文章摘要",
        "voteup_count": 12,
        "author": {"name": "作者甲"},
    }
}


def test_feed_from_answer() -> None:
    item = FeedItem.from_raw(ANSWER_RAW)
    assert item is not None
    assert item.kind == "answer"
    assert item.item_id == "111"
    assert item.qid == "222"
    assert item.title == "如果有机会移民，你会去哪里？"
    assert item.author == "大米小米"
    assert item.votes == 1025
    assert item.image_url.endswith(".jpg")
    assert "/question/222/answer/111" in item.url


def test_feed_from_article() -> None:
    item = FeedItem.from_raw(ARTICLE_RAW)
    assert item is not None
    assert item.kind == "article"
    assert item.title == "一篇文章的标题"
    assert item.url.endswith("/p/333")
    assert item.qid == ""


def test_feed_ignores_unknown_type() -> None:
    assert FeedItem.from_raw({"target": {"type": "pin", "id": 1}}) is None
    assert FeedItem.from_raw({}) is None


class FakeClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append(url)
        return self.pages.pop(0)


def test_fetch_recommend_pages() -> None:
    from zhtui.api.endpoints import fetch_recommend

    page1 = {"data": [ANSWER_RAW], "paging": {"is_end": False, "next": "https://x/next"}}
    page2 = {"data": [ARTICLE_RAW], "paging": {"is_end": True}}
    client = FakeClient([page1, page2])

    items, nxt = fetch_recommend(client, limit=10)
    assert [i.kind for i in items] == ["answer"]
    assert nxt == "https://x/next"

    more, nxt2 = fetch_recommend(client, next_url=nxt)
    assert [i.kind for i in more] == ["article"]
    assert nxt2 is None


def run_home(monkeypatch: pytest.MonkeyPatch, hot, feed, actions=None):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: hot)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: feed
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 50)) as pilot:
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#list-feed").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            if actions:
                await actions(app, pilot)
        return app

    return asyncio.run(go())


def test_switch_to_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import HotItem

    hot = [HotItem(qid="1", title="热榜标题", heat="1 万热度")]
    feed = ([FeedItem.from_raw(ANSWER_RAW)], None)

    async def check(app, pilot):
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if "推荐" in app.screen.query_one("#statusbar").content.plain:
                break
        rows = app.screen.query_one("#list-feed").children
        assert len(rows) == 1
        first = rows[0].query_one("Label").content.plain
        assert "如果有机会移民" in first
        assert "大米小米" in first
        assert "推荐 1 条" in app.screen.query_one("#statusbar").content.plain

    run_home(monkeypatch, hot, feed, check)


def test_feed_dedupes_on_append(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import HotItem

    first = FeedItem.from_raw(ANSWER_RAW)
    pages = {
        None: ([first], "next-url"),
        "next-url": ([first, FeedItem.from_raw(ARTICLE_RAW)], None),
    }

    async def check(app, pilot):
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if app.screen.query_one("#list-feed").children:
                break
        # 触发翻页：选中最后一条
        app.screen.query_one("#list-feed").index = 0
        app.screen.load_feed("next-url")
        for _ in range(80):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if len(app.screen.query_one("#list-feed").children) == 2:
                break
        labels = [
            c.query_one("Label").content.plain
            for c in app.screen.query_one("#list-feed").children
        ]
        assert len(labels) == 2, "重复条目应被去重"
        assert any("一篇文章的标题" in text for text in labels)

    monkeypatch.setattr(
        "zhtui.ui.home.fetch_hot", lambda client, limit=50: []
    )
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend",
        lambda client, next_url=None, limit=10: pages.get(next_url, ([], None)),
    )

    from zhtui.app import ZhtuiApp

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 50)) as pilot:
            await pilot.pause()
            await check(app, pilot)
        return app

    asyncio.run(go())


def test_feed_cards_and_expand(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐用卡片流：标题 + 作者 + 摘要，空格展开全文。"""
    from zhtui.app import ZhtuiApp

    content = "<p>" + "这是完整正文的第一段内容。" * 20 + "</p>"
    raw = {
        "target": {
            "type": "answer",
            "id": 777,
            "excerpt": "这是摘要",
            "content": content,
            "voteup_count": 42,
            "comment_count": 3,
            "created_time": 1764172800,
            "author": {"name": "卡片作者"},
            "question": {"id": 888, "title": "卡片标题"},
        }
    }
    item = FeedItem.from_raw(raw)

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await pilot.pause()

            # 推荐模式不显示右侧预览
            assert app.screen.query_one("#preview").styles.display == "none"

            first = app.screen.query_one("#list-feed").children[0].query_one("Label").content.plain
            assert not first.startswith("▸"), "行首不再有三角"
            assert first.startswith("1 "), "行首是序号"
            assert "卡片标题" in first
            assert "卡片作者" in first
            # 折叠时用完整正文取前两行（excerpt 有时只有半行）
            assert "这是完整正文的第一段内容" in first

            view = app.screen.query_one("#list-feed")
            view.index = 0
            await pilot.pause()
            await pilot.press("space")
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                text = view.children[0].query_one("Label").content.plain
                if "完整正文" in text:
                    break
            text = view.children[0].query_one("Label").content.plain
            assert not text.startswith("▾"), "展开后也没有三角"
            assert text.startswith("1 "), "展开后序号仍在行首"
            assert "这是完整正文的第一段内容" in text

        return app

    asyncio.run(go())


def test_status_follows_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import HotItem
    from zhtui.app import ZhtuiApp

    hot = [HotItem(qid="1", title="热榜标题", heat="1 万热度")]
    feed = [FeedItem.from_raw(ANSWER_RAW)]
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: hot)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (feed, None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await pilot.pause()
            await pilot.press("2")
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "推荐" in app.screen.query_one("#statusbar").content.plain:
                    break
            assert "推荐" in app.screen.query_one("#statusbar").content.plain

            await pilot.press("3")
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "热榜" in app.screen.query_one("#statusbar").content.plain:
                    break
            assert "热榜" in app.screen.query_one("#statusbar").content.plain
            assert app.screen.query_one("#preview").styles.display != "none"

    asyncio.run(go())


def test_append_keeps_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """续页追加后，原来选中的条目仍保持高亮（左侧竖线不丢）。"""
    first = FeedItem.from_raw(ANSWER_RAW)
    second = FeedItem.from_raw(ARTICLE_RAW)
    pages = {None: ([first], "next-url"), "next-url": ([second], None)}

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend",
        lambda client, next_url=None, limit=10: pages.get(next_url, ([], None)),
    )

    from zhtui.app import ZhtuiApp

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            view = app.screen.query_one("#list-feed")
            assert view.index == 0
            assert "-highlight" in view.children[0].classes

            app.screen.load_feed("next-url")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) == 2:
                    break
            assert len(view.children) == 2
            assert view.index == 0, "追加后选中项不应跳走"
            assert "-highlight" in view.children[0].classes, "选中竖线不应消失"

    asyncio.run(go())


def test_tabs_keep_independent_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐和热榜各自记住选中位置，切来切去互不影响。"""
    from zhtui.api.models import HotItem
    from zhtui.app import ZhtuiApp

    feed = [
        FeedItem.from_raw(
            {"target": {"type": "answer", "id": i, "excerpt": "x", "content": "<p>c</p>",
                        "author": {"name": f"作者{i}"}, "question": {"id": i, "title": f"推荐{i}"}}}
        )
        for i in range(1, 4)
    ]
    hot = [HotItem(qid=str(i), title=f"热榜{i}", heat=f"{i} 万热度") for i in range(1, 4)]

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: hot)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (feed, None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            feed_view = app.screen.query_one("#list-feed")
            hot_view = app.screen.query_one("#list-hot")
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(feed_view.children) == 3:
                    break
            feed_view.index = 2
            await pilot.pause()

            await pilot.press("3")  # 切热榜
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(hot_view.children) == 3:
                    break
            hot_view.index = 0
            await pilot.pause()

            await pilot.press("2")  # 切回推荐
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if feed_view.index == 2 and "-highlight" in feed_view.children[2].classes:
                    break
            assert feed_view.index == 2, "推荐应记得自己停在第 3 条"
            assert "-highlight" in feed_view.children[2].classes, "推荐的高亮/竖线应恢复"

            await pilot.press("3")
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if hot_view.index == 0 and "-highlight" in hot_view.children[0].classes:
                    break
            assert hot_view.index == 0, "热榜应记得自己停在第 1 条"
            assert "-highlight" in hot_view.children[0].classes
        return app

    asyncio.run(go())


def test_restore_selection_keeps_user_move(monkeypatch: pytest.MonkeyPatch) -> None:
    """回填回调是上一帧排的队，不能拿旧快照把用户刚移动的选中项弹回去。"""
    from zhtui.app import ZhtuiApp

    feed = [
        FeedItem.from_raw(
            {
                "target": {
                    "type": "answer",
                    "id": i,
                    "excerpt": "x",
                    "content": "<p>c</p>",
                    "author": {"name": f"作者{i}"},
                    "question": {"id": i, "title": f"推荐{i}"},
                }
            }
        )
        for i in range(1, 4)
    ]
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (feed, None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            screen = app.screen
            view = screen.query_one("#list-feed")
            for _ in range(100):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) == 3:
                    break
            view.index = 2
            await pilot.pause()

            # 模拟一次"过期的"恢复回调：它以为该停在第 1 条
            screen._restore_selection("feed", 0)
            await pilot.pause()

            assert view.index == 2, "用户已经移到第 3 条，回填不该覆盖"
            assert "-highlight" in view.children[2].classes, "高亮/竖线要跟着实际选中项"

    asyncio.run(go())

def test_expanded_card_body_is_not_bold(monkeypatch: pytest.MonkeyPatch) -> None:
    """展开后的正文不该因为 HTML 里的 <strong> 而整段变粗。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui import home as home_mod

    content = "<p>普通开头，<strong>这里原本是粗体</strong>，普通结尾。</p>"
    item = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 901,
                "excerpt": "摘要",
                "content": content,
                "author": {"name": "卡片作者"},
                "question": {"id": 902, "title": "卡片标题"},
            }
        }
    )
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    seen: list[dict] = []
    real_render = home_mod.html_render.render

    def spy(html: str, **kwargs):
        seen.append(kwargs)
        return real_render(html, **kwargs)

    monkeypatch.setattr("zhtui.ui.home.html_render.render", spy)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await pilot.pause()
            screen = app.screen
            row = screen.feed_rows[0]
            screen.feed_expanded.add(row.key)
            text = screen._card_text(1, row, 90)

        body_start = text.plain.index("普通开头")
        bold = [
            span
            for span in text.spans
            if span.style
            and "bold" in str(span.style)
            and span.end > body_start
        ]
        assert not bold, "展开后的正文不该有加粗"
        # 折叠态走 plain()（不带参数），展开态必须显式关掉强调
        assert seen[-1].get("emphasize") is False

    asyncio.run(go())

def test_enter_on_feed_card_pins_that_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐里回车进阅读页时，要把这条回答一起带过去（用于置顶）。"""
    from textual.screen import Screen

    from zhtui.app import ZhtuiApp

    captured: dict = {}

    class FakeReader(Screen):
        def __init__(self, qid, title="", focus=None):
            super().__init__()
            captured.update(qid=qid, title=title, focus=focus)

    monkeypatch.setattr("zhtui.ui.home.ReaderScreen", FakeReader)

    item = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 4242,
                "excerpt": "摘要",
                "content": "<p>卡片里的正文</p>",
                "voteup_count": 12,
                "comment_count": 3,
                "created_time": 1764172800,
                "author": {"name": "卡片作者"},
                "question": {"id": 555, "title": "卡片标题"},
            }
        }
    )
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

    asyncio.run(go())

    assert captured["qid"] == "555"
    focus = captured["focus"]
    assert focus is not None, "阅读页应收到置顶的那条回答"
    assert focus.aid == "4242"
    assert focus.votes == 12 and focus.comments == 3
    assert "卡片里的正文" in focus.content_html

def test_first_load_and_refresh_fetch_two_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """首屏和刷新一次拉两页；续页仍然只拉一页。"""
    from zhtui.app import ZhtuiApp

    calls: list[str | None] = []

    def make(start: int, next_url: str | None):
        items = [
            FeedItem.from_raw(
                {
                    "target": {
                        "type": "answer",
                        "id": start + i,
                        "excerpt": "摘要",
                        "content": "<p>正文</p>",
                        "author": {"name": f"作者{start + i}"},
                        "question": {"id": start + i, "title": f"问题{start + i}"},
                    }
                }
            )
            for i in range(6)
        ]
        return items, next_url

    def fetch(client, next_url=None, limit=10):
        calls.append(next_url)
        if next_url is None:
            return make(1, "https://x/page2")
        if next_url == "https://x/page2":
            return make(7, "https://x/page3")
        return make(13, None)

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr("zhtui.ui.home.fetch_recommend", fetch)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 12:
                    break
            await pilot.pause()

            assert len(view.children) == 12, "首屏应一次拉两页"
            assert calls == [None, "https://x/page2"]

            # 走到最后一条，触发续页（这次只该拉一页）
            view.index = len(view.children) - 1
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 18:
                    break
            await pilot.pause()
            assert len(view.children) == 18
            assert calls[-1] == "https://x/page3"
            assert len(calls) == 3, f"续页只该请求一页，实际 {calls}"

        return app

    asyncio.run(go())

def test_first_page_shows_before_second_arrives(monkeypatch: pytest.MonkeyPatch) -> None:
    """两页加载时，第一页到了就先上屏，别等第二页。"""
    import threading

    from zhtui.app import ZhtuiApp

    release = threading.Event()
    calls: list[str | None] = []

    def make(start: int, next_url: str | None):
        return (
            [
                FeedItem.from_raw(
                    {
                        "target": {
                            "type": "answer",
                            "id": start + i,
                            "excerpt": "摘要",
                            "content": "<p>正文</p>",
                            "author": {"name": f"作者{start + i}"},
                            "question": {"id": start + i, "title": f"问题{start + i}"},
                        }
                    }
                )
                for i in range(6)
            ],
            next_url,
        )

    def fetch(client, next_url=None, limit=10):
        calls.append(next_url)
        if next_url is None:
            return make(1, "https://x/page2")
        release.wait(5)  # 卡住第二页，模拟慢请求
        return make(7, None)

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr("zhtui.ui.home.fetch_recommend", fetch)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) == 6:
                    break
            await pilot.pause()
            assert len(view.children) == 6, "第一页应该先上屏"
            assert calls == [None, "https://x/page2"], "此时第二页正在请求"

            release.set()
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) == 12:
                    break
            await pilot.pause()
            assert len(view.children) == 12, "第二页到了再补上"

    try:
        asyncio.run(go())
    finally:
        release.set()


def test_second_page_arriving_elsewhere_shows_on_return(monkeypatch: pytest.MonkeyPatch) -> None:
    """首屏两页推荐：第二页在切到热榜后才到，切回推荐不能只剩第一页的 6 条。"""
    import threading

    from zhtui.app import ZhtuiApp

    release = threading.Event()

    def fetch(client, next_url=None, limit=10):
        if next_url is None:
            return _feed_page(1), "https://x/page2"
        release.wait(5)  # 卡住第二页，留出切标签的时间
        return _feed_page(7), None

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr("zhtui.ui.home.fetch_recommend", fetch)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            feed = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(feed.children) == 6:
                    break
            assert len(feed.children) == 6, "第一页应该先上屏"

            # 第二页还卡着，先切到热榜
            await pilot.press("3")
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.mode == "hot":
                    break
            assert app.screen.mode == "hot"

            release.set()
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(app.screen.feed_rows) == 12:
                    break
            assert len(app.screen.feed_rows) == 12, "第二页应该在后台收下"

            # 切回推荐：两页 12 条都得在
            await pilot.press("2")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(feed.children) == 12:
                    break
            assert len(feed.children) == 12, "切回推荐不能只剩第一页的 6 条"
            assert "推荐 12 条" in app.screen.query_one("#statusbar").content.plain

    try:
        asyncio.run(go())
    finally:
        release.set()


def _feed_page(start: int, n: int = 6) -> list[FeedItem]:
    return [
        FeedItem.from_raw(
            {
                "target": {
                    "type": "answer",
                    "id": start + i,
                    "excerpt": "摘要",
                    "content": "<p>正文</p>",
                    "author": {"name": f"作者{start + i}"},
                    "question": {"id": start + i, "title": f"问题{start + i}"},
                }
            }
        )
        for i in range(n)
    ]


def _mount_feed(monkeypatch: pytest.MonkeyPatch):
    from zhtui.app import ZhtuiApp

    def fetch(client, next_url=None, limit=10):
        return (_feed_page(1), "p2") if next_url is None else (_feed_page(7), None)

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr("zhtui.ui.home.fetch_recommend", fetch)

    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


def test_refresh_resets_selection_to_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """停在后面的条目上按 r 刷新，选中要回到第一条。"""

    async def go():
        app = _mount_feed(monkeypatch)
        async with app.run_test(size=(100, 40)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 12:
                    break
            view.index = 8
            await pilot.pause()
            assert view.index == 8

            await pilot.press("r")
            for _ in range(200):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.selection["feed"] == 0 and len(view.children) >= 12:
                    break
            await pilot.pause()

            assert view.index == 0, "刷新后应选中第一条"
            assert app.screen.selection["feed"] == 0

    asyncio.run(go())


def test_hot_refresh_resets_selection_to_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.api.models import HotItem
    from zhtui.app import ZhtuiApp

    items = [HotItem(qid=str(i), title=f"热榜问题{i}", heat=f"{i} 万热度") for i in range(1, 21)]
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: items)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.press("3")
            view = app.screen.query_one("#list-hot")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 20:
                    break
            view.index = 12
            await pilot.pause()

            await pilot.press("r")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.selection["hot"] == 0 and len(view.children) >= 20:
                    break
            await pilot.pause()
            assert view.index == 0, "刷新后应选中第一条"

    asyncio.run(go())


def test_refresh_scrolls_back_to_top(monkeypatch: pytest.MonkeyPatch) -> None:
    """只滚轮往下翻、没动选中时，刷新也回到第一条（滚动位置归零）。"""

    async def go():
        app = _mount_feed(monkeypatch)
        async with app.run_test(size=(100, 24)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 12:
                    break
            await pilot.pause()
            view.scroll_to(y=30, animate=False)
            await pilot.pause()
            assert view.scroll_y > 0

            await pilot.press("r")
            for _ in range(200):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 12 and view.scroll_y == 0:
                    break
            await pilot.pause()
            assert view.scroll_y == 0, "刷新后视图回到顶部"

    asyncio.run(go())


def test_switching_tabs_does_not_rebuild(monkeypatch: pytest.MonkeyPatch) -> None:
    """两个列表都已有数据时，来回切标签不该再重排（会闪一下）。"""
    from zhtui.api.models import HotItem
    from zhtui.app import ZhtuiApp
    from zhtui.ui.home import HomeScreen

    monkeypatch.setattr(
        "zhtui.ui.home.fetch_hot",
        lambda client, limit=50: [HotItem(qid=str(i), title=f"热榜{i}", heat="1 万热度") for i in range(1, 11)],
    )
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (_feed_page(1), None)
    )
    # 切到关注再切回来时不要真的发请求
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_moments", lambda client, next_url=None, limit=10: ([], None)
    )

    calls: list[str] = []
    original = HomeScreen.fill_rows

    def spy(self, mode, select=None):
        calls.append(mode)
        return original(self, mode, select)

    monkeypatch.setattr(HomeScreen, "fill_rows", spy)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            screen = app.screen
            feed = screen.query_one("#list-feed")
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(feed.children) >= 6:
                    break
            feed.index = 3
            await pilot.pause()

            # 第一次进热榜会把数据拉下来，这次允许重排
            await pilot.press("3")
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(screen.query_one("#list-hot").children) >= 6:
                    break
            await pilot.pause()
            before = len(calls)

            for key in ("1", "2", "1", "2"):
                await pilot.press(key)
                await pilot.pause()

            assert calls[before:] == [], f"切换标签不该重排，实际 {calls[before:]}"
            assert feed.index == 3, "推荐应记得自己的选中位置"
            assert screen.query_one("#list-hot").index == 0

    asyncio.run(go())


def test_article_card_is_tagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐流里的文章卡片要带 [文章] 标记，回答卡片没有。"""
    from zhtui.app import ZhtuiApp

    answer = FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": 1,
                "excerpt": "回答摘要",
                "content": "<p>回答正文</p>",
                "author": {"name": "答主"},
                "question": {"id": 1, "title": "回答的标题"},
            }
        }
    )
    article = FeedItem.from_raw(
        {
            "target": {
                "type": "article",
                "id": 2,
                "title": "文章的标题",
                "excerpt": "文章摘要",
                "content": "<p>文章正文</p>",
                "author": {"name": "作者"},
            }
        }
    )
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend",
        lambda client, next_url=None, limit=10: ([answer, article], None),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            view = app.screen.query_one("#list-feed")
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(view.children) >= 2:
                    break
            await pilot.pause()
            labels = [child.query_one("Label").content.plain for child in view.children]
            assert "[文章]" not in labels[0], "回答卡片不该有文章标记"
            assert "[文章] 文章的标题" in labels[1], "文章卡片要有标记"
            assert labels[1].startswith("2 [文章] "), "序号后面紧跟标记"

    asyncio.run(go())


def test_zero_counts_are_shown_on_card(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐卡片上赞和评论为 0 也要显示。"""
    from zhtui.app import ZhtuiApp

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
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([item], None)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-feed").children:
                    break
            await pilot.pause()
            label = app.screen.query_one("#list-feed").children[0].query_one("Label")
            text = label.content.plain
            assert "▲0" in text and "收藏0" in text and "评论0" in text, text

    asyncio.run(go())
