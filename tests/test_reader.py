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


def run_reader(monkeypatch: pytest.MonkeyPatch, actions=None):
    from zhtui.app import ZhtuiApp
    from zhtui.ui.reader import ReaderScreen

    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers", lambda client, qid, offset=0, limit=10: (QUESTION, ANSWERS, False)
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            app.push_screen(ReaderScreen("123", "如何看待这件事？"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#answers").children:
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
        assert expanded.count("这是一段很长的回答正文") > collapsed.count("这是一段很长的回答正文")
        assert again.count("这是一段很长的回答正文") == collapsed.count("这是一段很长的回答正文")

    run_reader(monkeypatch, check)


def test_status_shows_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        status = app.screen.query_one("#reader-status").content.plain
        assert "2 个回答" in status

    run_reader(monkeypatch, check)
