"""外壳：挂载、帮助、登录态补昵称、登录后主屏。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import HotItem
from zhtui.app import HelpScreen, ZhtuiApp
from zhtui.config import Config
from zhtui.session import Session
from zhtui.ui.home import HomeScreen
from zhtui.ui.login import LoginScreen


def test_mounts_as_guest_and_quits() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config(theme="light"), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)
            assert "未登录" in app.screen.query_one("#who").content.plain
            assert app.theme == "light"
            await pilot.press("q")

    asyncio.run(run())


def test_help_modal_opens_and_closes() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run())


def test_logged_in_session_shows_home() -> None:
    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)
            assert "小明" in app.screen.query_one("#who").content.plain

    asyncio.run(run())


def test_imported_session_fills_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("zhtui.api.client.Client.me", lambda self: {"name": "导入用户"})
    monkeypatch.setattr("zhtui.api.client.Client.fill_missing_cookies", lambda self: None)

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "zc0"}))
        async with app.run_test() as pilot:
            for _ in range(50):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.session and app.session.user:
                    break
            assert app.session is not None
            assert app.session.user.get("name") == "导入用户"
            assert "导入用户" in app.screen.query_one("#who").content.plain

    asyncio.run(run())


def test_home_renders_hot_list(monkeypatch: pytest.MonkeyPatch) -> None:
    items = [
        HotItem(
            qid="1",
            title="如何看待上海一女教师上课时被老鼠钻进裤子，强忍恐惧隔裤捏鼠上完整节课？",
            heat="1.2万 热度",
            answers=12,
        ),
        HotItem(qid="2", title="为什么年轻人", heat="9800 热度"),
    ]
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: items)

    async def run() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test() as pilot:
            await pilot.press("3")  # 切到热榜
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                children = app.screen.query_one("#list-hot").children
                if children and children[0].size.height:
                    break
            children = app.screen.query_one("#list-hot").children
            assert len(children) == 2
            # 长标题：两行标题 + 一行热度 = 3 行
            assert children[0].size.height == 3, "长标题应占三行（含热度行）"
            # 短标题：一行标题 + 一行热度（热度独占一行）= 2 行
            assert children[1].size.height == 2, "短标题应占两行"
            short = children[1].query_one("Label").content.plain.split("\n")
            assert short[-1].strip() == "9800 热度", "热度应单独占一行"
            preview = app.screen.query_one("#preview-body").content.plain
            assert "如何看待上海一女教师" in preview
            assert "1.2万 热度" in preview
            assert "qid" not in preview

    asyncio.run(run())


def test_help_lists_each_shortcut_once() -> None:
    """帮助用通用写法：每个快捷键只出现一次，不按页面重复列。"""
    from textual.widgets import Static

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=None)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            for _ in range(30):
                await pilot.pause()
                await asyncio.sleep(0.02)
            body = app.screen.query_one("#dialog-body Static", Static).content.plain
            for keys in ("q", "?", "b", "1 / 2", "↑ ↓", "⏎", "space", "c", "o", "t", "r / R", "g / G", "esc", "s"):
                count = body.count("  " + keys + " ")
                assert count == 1, f"{keys!r} 应只出现一次，实际 {count}"
            assert "全局" not in body, "不应该再按页面分组"
            # 底栏用简称，完整说明留在帮助里
            for full in ("打开 / 确认 / 修改", "评论页展开全部", "用浏览器打开", "返回上一页 / 关闭弹层"):
                assert full in body, f"帮助里应有完整说明：{full}"

    asyncio.run(go())
