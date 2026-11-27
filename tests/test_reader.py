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
        lambda client, qid, offset=0, limit=10: (payload, ANSWERS, False),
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


def test_reader_shows_question_and_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        q = app.screen.query_one("#question-panel").content.plain
        assert "如何看待这件事？" in q
        assert "问题描述在此" in q
        assert "42 回答" in q
        items = app.screen.query_one("#answers").children
        assert len(items) == 2
        first = items[0].query_one("Label").content.plain
        assert "答主甲" in first
        assert first.startswith("▸ "), "收起状态用 ▸ 标记"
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

        assert collapsed.startswith("▸ ")
        assert expanded.startswith("▾ "), "展开后标记变成 ▾"
        assert "-highlight" in view.children[0].classes, "展开后应仍保持选中态（左侧竖线）"
        assert expanded.count("这是一段很长的回答正文") > collapsed.count("这是一段很长的回答正文")
        assert again.count("这是一段很长的回答正文") == collapsed.count("这是一段很长的回答正文")

    run_reader(monkeypatch, check)


def test_status_shows_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        status = app.screen.query_one("#reader-status").content.plain
        # QUESTION.answer_count = 42，当前加载了 2 条
        assert "2 / 42 个回答" in status

    run_reader(monkeypatch, check)


def test_status_falls_back_to_loaded_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """拿不到回答总数时，只显示已加载数，不要显示 0 或空。"""
    empty_total = Question(qid="123", title="如何看待这件事？", answer_count=0)

    async def check(app, pilot):
        status = app.screen.query_one("#reader-status").content.plain
        assert status.startswith("2 个回答")
        assert "/" not in status.split("·")[0]

    run_reader(monkeypatch, check, question=empty_total)


def test_fetch_answers_reads_total_from_paging() -> None:
    """paging.totals 才是回答总数（网页上「共 N 个回答」用的就是它）。"""
    from zhtui.api.endpoints import fetch_answers

    class FakeClient:
        def get(self, url, params=None, headers=None):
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

    question, answers, has_more = fetch_answers(FakeClient(), "123", limit=10)
    assert question.answer_count == 128
    assert has_more is True
    assert answers[0].aid == "7"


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
        lambda client, qid, offset=0, limit=10: (QUESTION, long_answers, False),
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
