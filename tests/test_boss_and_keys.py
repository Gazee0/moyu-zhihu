"""老板键 + 去掉 j/k、n/p。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import Answer, Author, Comment, FeedItem, Question
from zhtui.config import Config
from zhtui.session import Session

FEED = [
    FeedItem.from_raw(
        {
            "target": {
                "type": "answer",
                "id": i,
                "excerpt": "摘要",
                "content": "<p>正文</p>",
                "author": {"name": f"作者{i}"},
                "question": {"id": i, "title": f"问题{i}"},
            }
        }
    )
    for i in range(1, 8)
]

QUESTION = Question(qid="1", title="问题", answer_count=2)
ANSWERS = [
    Answer(aid=f"a{i}", qid="1", author=Author(name=f"答主{i}"), content_html="<p>正文</p>", votes=3)
    for i in range(3)
]
COMMENTS = [Comment(cid="c1", author="甲", content_html="<p>评论</p>", votes=3)]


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


def make_app(monkeypatch: pytest.MonkeyPatch):
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.app.Client", FakeClient)
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: (FEED, None)
    )
    monkeypatch.setattr(
        "zhtui.ui.reader.fetch_answers",
        lambda client, qid, offset=0, limit=10: (QUESTION, ANSWERS, False),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (COMMENTS, None, 1),
    )
    return ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))


async def settle(pilot, rounds: int = 30) -> None:
    for _ in range(rounds):
        await pilot.pause()
        await asyncio.sleep(0.02)


def test_jk_no_longer_move(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            view = app.screen.query_one("#list-feed")
            assert view.index == 0
            await pilot.press("j")
            await pilot.press("k")
            await settle(pilot, 5)
            assert view.index == 0, "j/k 不该再移动选中"
            await pilot.press("down")
            await settle(pilot, 5)
            assert view.index == 1, "方向键仍然可以移动"

    asyncio.run(go())


def test_np_do_nothing_in_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.reader import ReaderScreen

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ReaderScreen("1", "问题"))
            await settle(pilot)
            view = app.screen.query_one("#answers")
            before = view.index
            await pilot.press("n")
            await pilot.press("p")
            await settle(pilot, 5)
            assert view.index == before, "n/p 不该再切换上一条/下一条"

    asyncio.run(go())


def test_boss_key_toggles_screen_and_title(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.boss import BossScreen

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            view = app.screen.query_one("#list-feed")
            await pilot.press("down")
            await settle(pilot, 5)
            before_index = view.index
            title = app.title

            await pilot.press("b")
            await settle(pilot, 10)
            assert isinstance(app.screen, BossScreen), "按 m 应该切到掩护页"
            assert app.title == "Windows PowerShell", "终端标题也要换掉"
            log = app.screen.query_one("#boss-log").content.plain
            assert "make -j8" in log and "Building CXX object" in log, log[:80]

            await pilot.press("b")
            await settle(pilot, 10)
            assert not isinstance(app.screen, BossScreen)
            assert app.title == title, "退出掩护页要恢复标题"
            assert view.index == before_index, "回来时选中位置不该丢"

    asyncio.run(go())


def test_boss_key_works_in_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.boss import BossScreen
    from zhtui.ui.comments import CommentsScreen

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            await settle(pilot)
            await pilot.press("b")
            await settle(pilot, 10)
            assert isinstance(app.screen, BossScreen), "评论页里 m 也要能当老板键"

    asyncio.run(go())


def test_any_key_leaves_boss_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.ui.boss import BossScreen

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            await pilot.press("b")
            await settle(pilot, 10)
            assert isinstance(app.screen, BossScreen)
            await pilot.press("space")
            await settle(pilot, 10)
            assert not isinstance(app.screen, BossScreen), "按任意键回到原来的界面"

    asyncio.run(go())


def test_boss_key_does_not_eat_typing(monkeypatch: pytest.MonkeyPatch) -> None:
    """输入框里打字时，b 只是普通字符，不触发老板键。"""
    from textual.widgets import Input

    from zhtui.ui.boss import BossScreen
    from zhtui.ui.login import CookieModal

    async def go() -> None:
        app = make_app(monkeypatch)
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CookieModal())
            await settle(pilot, 10)
            box = app.screen.query_one("#cookie-input", Input)
            box.focus()
            await pilot.press("b")
            await settle(pilot, 5)
            assert not isinstance(app.screen, BossScreen)
            assert box.value == "b", box.value

    asyncio.run(go())
