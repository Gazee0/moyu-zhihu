"""阅读页：问题区 + 回答列表 + 空格展开。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import Answer, Author, Question
from zhtui.config import Config
from zhtui.session import Session

LONG_BODY = "<p>" + "这是一段很长的回答正文，" * 20 + "</p>"

QUESTION = Question(qid="123", title="如何看待这件事？", detail_html="<p>问题描述在此</p>", answer_count=42)
ANSWERS = [
    Answer(
        aid="a1",
        qid="123",
        author=Author(name="答主甲"),
        content_html=LONG_BODY,
        votes=457,
        comments=12,
        created=1700000000,
    ),
    Answer(
        aid="a2",
        qid="123",
        author=Author(name="答主乙"),
        content_html="<p>第二条回答</p>",
        votes=8,
    ),
]


def run_reader(monkeypatch: pytest.MonkeyPatch, actions=None, question: Question | None = None):
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    payload = question or QUESTION
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (payload, ANSWERS, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            app.push_screen(ReaderScreen("123", "如何看待这件事？"))
            for _ in range(250):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    items = app.screen.query_one("#answers").children
                    # ListItem 的 Label 是异步挂上去的，光有 children 还不够
                    if items and items[0].query("Label"):
                        break
                except Exception:
                    continue
            if actions:
                await actions(app, pilot)
        return app

    return asyncio.run(go())


def answer_items(view):
    """列表项里去掉末尾的「已被折叠」提示行。"""
    return [child for child in view.children if getattr(child, "id", None) != "hidden-hint"]


def test_reader_shows_question_and_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        q = app.screen.query_one("#question-panel").content.plain
        assert "如何看待这件事？" in q
        assert "问题描述在此" in q
        assert "42 回答" not in q, "回答数只放底部状态栏，问题区不再重复"
        view = app.screen.query_one("#answers")
        items = answer_items(view)
        assert len(items) == 2
        assert view.index == 0, "进页面默认选中第一条"
        assert "-highlight" in items[0].classes, "第一条要有选中竖线"
        first = items[0].query_one("Label").content.plain
        assert "答主甲" in first
        assert first.startswith("1 "), "行首就是序号，不留对齐空白"
        assert "空格展开" not in first

    run_reader(monkeypatch, check)


def test_space_expands_and_collapses(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#answers")
        view.index = 0
        await pilot.pause()
        collapsed = view.children[0].query_one("Label").content.plain
        await pilot.press("space")
        await pilot.pause()
        expanded = view.children[0].query_one("Label").content.plain
        await pilot.press("space")
        await pilot.pause()
        again = view.children[0].query_one("Label").content.plain

        assert collapsed.startswith("1 ")
        assert expanded.startswith("1 "), "展开后行首仍是序号，不是三角"
        assert "-highlight" in view.children[0].classes, "展开后应仍保持选中态（左侧竖线）"
        assert expanded.count("这是一段很长的回答正文") > collapsed.count("这是一段很长的回答正文")
        assert again.count("这是一段很长的回答正文") == collapsed.count("这是一段很长的回答正文")

    run_reader(monkeypatch, check)


def test_status_shows_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        status = app.screen.query_one("#statusbar").content.plain
        # QUESTION.answer_count = 42，当前选中第 1 条
        assert "1 / 42 个回答" in status

    run_reader(monkeypatch, check)


def test_status_falls_back_to_loaded_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """拿不到回答总数时，只显示已加载数，不要显示 0 或空。"""
    empty_total = Question(qid="123", title="如何看待这件事？", answer_count=0)

    async def check(app, pilot):
        status = app.screen.query_one("#statusbar").content.plain
        # 总数未知时退回已加载数：当前第 1 条 / 已加载 2 条
        assert status.startswith("1 / 2 个回答")

    run_reader(monkeypatch, check, question=empty_total)


def test_fetch_answers_uses_feeds_and_reads_total() -> None:
    """回答列表走 feeds 接口（和网页默认排序一致），总数来自 answers 的 paging.totals。"""
    from zhtui.api.endpoints import fetch_answers

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, url, params=None, headers=None):
            self.calls.append(url)
            if "/feeds" in url:
                return {
                    "data": [
                        {
                            "target": {
                                "id": 7,
                                "content": "<p>正文</p>",
                                "author": {"name": "答主"},
                                "voteup_count": 3,
                                "question": {"title": "问题"},
                            }
                        }
                    ],
                    "paging": {"next": "https://www.zhihu.com/api/v4/questions/123/feeds?cursor=x&offset=1"},
                }
            return {
                "data": [
                    {
                        "id": 7,
                        "content": "<p>正文</p>",
                        "author": {"name": "答主"},
                        "question": {"title": "问题", "detail": "", "answer_count": 0},
                    }
                ],
                "paging": {"is_end": False, "totals": 128},
            }

    client = FakeClient()
    question, answers, has_more = fetch_answers(client, "123", limit=10)
    assert question.answer_count == 128
    assert has_more is True
    assert answers[0].aid == "7"
    assert answers[0].votes == 3
    assert any("/feeds" in url for url in client.calls), client.calls


def test_feeds_paging_follows_cursor() -> None:
    """feeds 不支持 offset，翻页必须跟着 paging.next 走。"""
    from zhtui.api.endpoints import fetch_answers

    class FakeClient:
        def __init__(self) -> None:
            self.urls: list[str] = []

        def get(self, url, params=None, headers=None):
            self.urls.append(url)
            if "/feeds" not in url:
                return {"data": [], "paging": {"totals": 30}}
            if "cursor=page2" in url:
                return {"data": [], "paging": {}}
            return {
                "data": [
                    {
                        "target": {
                            "id": 1,
                            "content": "<p>x</p>",
                            "author": {"name": "a"},
                            "question": {"title": "问题"},
                        }
                    }
                ],
                "paging": {"next": "https://www.zhihu.com/api/v4/questions/1/feeds?cursor=page2&offset=1"},
            }

    client = FakeClient()
    fetch_answers(client, "1", limit=10)
    _q, page2, has_more = fetch_answers(client, "1", offset=10, limit=10)
    assert any("cursor=page2" in url for url in client.urls), client.urls
    assert has_more is False
    assert page2 == []


def test_expand_scrolls_item_to_top(monkeypatch: pytest.MonkeyPatch) -> None:
    """展开靠下的回答后，应把这条滚到视口顶部附近。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    long_answers = [
        Answer(
            aid=f"a{i}",
            qid="123",
            author=Author(name=f"答主{i}"),
            content_html="<p>" + f"第{i}条正文。" * 120 + "</p>",
            votes=10,
        )
        for i in range(1, 9)
    ]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (QUESTION, long_answers, False),
    )

    async def go() -> tuple[float, int]:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(110, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(250):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    items = app.screen.query_one("#answers").children
                    # ListItem 的 Label 是异步挂上去的，光有 children 还不够
                    if items and items[0].query("Label"):
                        break
                except Exception:
                    continue
            view = app.screen.query_one("#answers")
            view.index = 5
            await pilot.pause()
            await pilot.press("space")
            await asyncio.sleep(0.4)
            await pilot.pause()
            return view.scroll_y, view.children[5].region.y

    scroll_y, item_y = asyncio.run(go())
    assert scroll_y > 0, "展开后应发生滚动"
    assert item_y < 10, f"展开的回答应滚到视口上方，实际 y={item_y}"

# ---- 翻页：防抖 + 保持选中 ----


def _answers(count: int, start: int = 1) -> list[Answer]:
    return [
        Answer(
            aid=f"a{start + i}",
            qid="123",
            author=Author(name=f"答主{start + i}"),
            content_html="<p>" + f"第{start + i}条正文。" * 20 + "</p>",
            votes=10,
        )
        for i in range(count)
    ]


def run_paged_reader(monkeypatch: pytest.MonkeyPatch, body) -> list[int]:
    """20 条 + 10 条的假分页，返回调用记录。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    calls: list[int] = []
    first, second = _answers(20), _answers(10, start=21)

    def fetch(client, qid, **kwargs):
        offset = kwargs.get("offset", 0)
        calls.append(offset)
        if offset == 0:
            return Question(qid="123", title="问题", answer_count=30), first, True
        if offset == 20:
            return Question(qid="123", title="问题", answer_count=30), second, False
        return Question(qid="123", title="问题", answer_count=30), [], False

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    monkeypatch.setattr("zhtui.ui.reader.fetch_answers", fetch)

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    view = app.screen.query_one("#answers")
                    if view.children and view.children[0].query("Label"):
                        break
                except Exception:
                    continue
            await body(app, pilot)
        return app

    asyncio.run(go())
    return calls


def test_load_more_is_debounced(monkeypatch: pytest.MonkeyPatch) -> None:
    """停在最后一条时连按，只应该发一次续页请求。"""
    from textual.widgets import ListView

    async def body(app, pilot) -> None:
        screen = app.screen
        view = screen.query_one("#answers")
        # 等首页加载完（busy 落回 False）再模拟连按
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if not screen.busy:
                break
        # 停到最后一条，并同步连调三次（模拟一次按键风暴）
        view.index = len(view.children) - 1
        for _ in range(3):
            screen.on_list_view_highlighted(ListView.Highlighted(view, view.children[-1]))
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if len(view.children) == 30:
                break

    calls = run_paged_reader(monkeypatch, body)
    assert calls == [0, 20], f"续页只该请求一次，实际 {calls}"


def test_load_more_keeps_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """续页加载后，选中项应该还停在原来那条，不跳到新加载的第一条。"""

    async def body(app, pilot) -> None:
        view = app.screen.query_one("#answers")
        view.index = 19  # 最后一条
        await pilot.pause()
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if len(view.children) == 30:
                break
        await pilot.pause()

        assert len(view.children) == 30
        assert view.index == 19, "选中项不该跳到新加载的条目上"
        item = view.children[19]
        top = view.region.y
        assert top <= item.region.y < top + view.region.height, "选中项要留在可视区内"

    run_paged_reader(monkeypatch, body)

# ---- 从推荐点进来：置顶那条回答 ----


def run_focus_reader(monkeypatch: pytest.MonkeyPatch, focus, body, page=None, full=None):
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    page = page if page is not None else [focus, *_answers(3)]
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (
            Question(qid="123", title="问题", answer_count=30),
            page if kwargs.get("offset", 0) == 0 else [],
            False,
        ),
    )
    if full is not None:
        monkeypatch.setattr("zhtui.ui.reader.fetch_answer", lambda client, aid: full)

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

    monkeypatch.setattr("zhtui.app.Client", FakeClient)

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            app.push_screen(ReaderScreen("123", "问题", focus=focus))
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    view = app.screen.query_one("#answers")
                    if view.children and view.children[0].query("Label"):
                        break
                except Exception:
                    continue
            await asyncio.sleep(0.2)
            await pilot.pause()
            await body(app, pilot)

    asyncio.run(go())


def test_pins_feed_answer_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """从推荐点进来的回答排第一，默认排序里重复的那条要去掉。"""
    focus = Answer(
        aid="focus1",
        qid="123",
        author=Author(name="我点的那位"),
        content_html="<p>点进来的正文内容</p>",
        votes=7,
    )
    others = _answers(3)

    async def body(app, pilot) -> None:
        screen = app.screen
        view = screen.query_one("#answers")
        assert [a.aid for a in screen.answers] == ["focus1", "a1", "a2", "a3"]
        first = view.children[0].query_one("Label").content.plain
        assert view.index == 0, "进页面时选中项应该是置顶的那条"
        assert "-highlight" in view.children[0].classes, "置顶那条要有选中竖线"
        assert "点进来的正文内容" in first, "置顶那条默认展开，直接看全文"
        assert first.startswith("1 "), "置顶那条行首是序号"
        assert "1 / 30 个回答" in screen.query_one("#statusbar").content.plain

    run_focus_reader(monkeypatch, focus, body, page=[others[0], focus, others[1], others[2]])


def test_fetches_focus_content_when_feed_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """推荐流没带正文时，进阅读页补一次 /answers/{aid}。"""
    focus = Answer(aid="focus2", qid="123", author=Author(name="某人"), content_html="")
    full = Answer(
        aid="focus2",
        qid="123",
        author=Author(name="某人"),
        content_html="<p>补回来的完整正文</p>",
        votes=99,
    )

    async def body(app, pilot) -> None:
        view = app.screen.query_one("#answers")
        text = view.children[0].query_one("Label").content.plain
        assert "补回来的完整正文" in text
        assert view.children[0].query_one("Label")

    run_focus_reader(monkeypatch, focus, body, page=[focus, *_answers(2)], full=full)

def test_reader_renders_once_when_entering_from_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    """从推荐进来时不预渲染：等回答列表回来一次性画，避免闪两次。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui import reader as reader_mod
    from zhtui.ui.reader import ReaderScreen

    focus = Answer(
        aid="focus9",
        qid="123",
        author=Author(name="我点的"),
        content_html="<p>置顶正文</p>",
        votes=3,
    )
    calls: list[str] = []

    def spy_fill(self, select=None):
        calls.append("fill")
        return original_fill(self, select)

    original_fill = ReaderScreen.fill_answers

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (
            Question(qid="123", title="问题", answer_count=5),
            [focus, *_answers(2)],
            False,
        ),
    )
    monkeypatch.setattr(ReaderScreen, "fill_answers", spy_fill)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 40)) as pilot:
            app.push_screen(ReaderScreen("123", "问题", focus=focus))
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await asyncio.sleep(0.2)
            await pilot.pause()
            view = app.screen.query_one("#answers")
            assert len(answer_items(view)) == 3
            assert "置顶正文" in view.children[0].query_one("Label").content.plain

    asyncio.run(go())
    assert calls == ["fill"], f"只该渲染一次，实际 {calls}"


def test_collapsed_answer_body_takes_at_most_three_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    """收起态一条回答最多 3 行：作者行 + 正文最多 2 行（按显示宽度裁）。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    long_body = "<p>" + "这个问题的关键在于长期盈利能不能持续增长，而不是短期的涨跌。" * 6 + "</p>"
    answers = [
        Answer(
            aid=f"a{i}",
            qid="123",
            author=Author(name=f"答主{i}"),
            content_html=long_body,
            votes=10,
            comments=2,
            created=1700000000,
        )
        for i in range(3)
    ]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (QUESTION, answers, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(60, 50)) as pilot:
            app.push_screen(ReaderScreen("123", "如何看待这件事？"))
            for _ in range(250):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    items = app.screen.query_one("#answers").children
                    if items and items[0].query("Label"):
                        break
                except Exception:
                    continue
            for _ in range(10):
                await pilot.pause()
                await asyncio.sleep(0.02)

            items = answer_items(app.screen.query_one("#answers"))
            heights = [item.region.height for item in items]
            # 作者行 1 行 + 正文最多 3 行 = 4 行
            assert heights == [4, 4, 4], f"收起态正文最多 3 行（含作者行 4 行），实际 {heights}"
            label = items[0].query_one("Label").content.plain
            assert "…" in label, "被截断的正文要有省略号"

    asyncio.run(go())


def test_answer_header_shows_favorites(monkeypatch: pytest.MonkeyPatch) -> None:
    """回答的收藏数显示在作者行（有值才显示）。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    answers = [
        Answer(
            aid="a1",
            qid="123",
            author=Author(name="答主甲"),
            content_html="<p>正文</p>",
            votes=10,
            comments=3,
            favlists=42,
        )
    ]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (QUESTION, answers, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(200):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            header = app.screen.query_one("#answers").children[0].query_one("Label").content.plain
            assert "收藏42" in header.splitlines()[0], header

    asyncio.run(go())


def test_zero_comment_count_is_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    """评论数为 0 也要显示「0 评论」。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    answers = [
        Answer(aid="a1", qid="123", author=Author(name="答主甲"), content_html="<p>正文</p>", votes=10)
    ]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (QUESTION, answers, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(200):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            header = app.screen.query_one("#answers").children[0].query_one("Label").content.plain
            assert "评论0" in header.splitlines()[0], header

    asyncio.run(go())


def test_c_opens_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    """阅读页按 c 进入这条回答的评论。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen
    from zhtui.ui.reader import ReaderScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([], None, 0),
    )
    answers = [
        Answer(aid="a1", qid="123", author=Author(name="答主甲"), content_html="<p>正文</p>", votes=5)
    ]
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (QUESTION, answers, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(200):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await pilot.press("c")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if isinstance(app.screen, CommentsScreen):
                    break
            assert isinstance(app.screen, CommentsScreen), type(app.screen).__name__
            assert app.screen.aid == "a1"

    asyncio.run(go())


def test_status_position_follows_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """阅读页状态栏的「第几条」跟着选中变化。"""
    async def check(app, pilot):
        view = app.screen.query_one("#answers")
        view.index = 1
        for _ in range(30):
            await pilot.pause()
            await asyncio.sleep(0.02)
            status = app.screen.query_one("#statusbar").content.plain
            if status.startswith("2 /"):
                break
        assert status.startswith("2 / 42 个回答"), status

    run_reader(monkeypatch, check)


def test_hidden_answers_count_in_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """已经到底但接口总数更多时，状态栏显示「已折叠 N」。"""
    async def check(app, pilot):
        status = app.screen.query_one("#statusbar").content.plain
        assert "已折叠 40" in status, status

    run_reader(monkeypatch, check)


def test_collapsed_answer_shows_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """单条被折叠的回答显示说明，而不是空白。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    answers = [
        Answer(
            aid="a1",
            qid="123",
            author=Author(name="答主"),
            content_html="",
            collapsed=True,
            collapse_reason="包含违规内容",
        )
    ]
    question = Question(qid="123", title="问题", answer_count=1)
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, **kwargs: (question, answers, False),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            label = app.screen.query_one("#answers").children[0].query_one("Label").content.plain
            assert "已被知乎折叠" in label, label
            assert "包含违规内容" in label, label
            status = app.screen.query_one("#statusbar").content.plain
            assert "已折叠 1" in status, status

    asyncio.run(go())


def test_t_toggles_answer_sort(monkeypatch: pytest.MonkeyPatch) -> None:
    """阅读页按 t：默认 ↔ 最新，重新拉取并回到第一条。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    calls: list[str] = []

    def fake(client, qid, **kwargs):
        calls.append(kwargs.get("sort_by", "default"))
        return QUESTION, ANSWERS, False

    monkeypatch.setattr("zhtui.ui.reader.fetch_answers", fake)

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("123", "问题"))
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            assert "回答排序：默认" in app.screen.query_one("#statusbar").content.plain

            await pilot.press("t")
            for _ in range(120):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children and "回答排序：按时间" in app.screen.query_one("#statusbar").content.plain:
                        break
                except Exception:
                    continue
            assert "created" in calls, calls
            assert "回答排序：按时间" in app.screen.query_one("#statusbar").content.plain
            assert app.screen.query_one("#answers").index == 0

    asyncio.run(go())
