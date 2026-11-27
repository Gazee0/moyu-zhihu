"""右侧预览：标题、统计、摘要、图片提示。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import HotItem
from zhtui.config import Config
from zhtui.session import Session


def run_preview(
    item: HotItem, config: Config, monkeypatch, timeout: float = 4.0, size: tuple[int, int] = (79, 50)
) -> str:
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [item])

    async def go():
        app = ZhtuiApp(config=config, session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        text = ""
        async with app.run_test(size=size) as pilot:
            await pilot.press("2")  # 1 是推荐，2 才是热榜
            deadline = time.time() + timeout
            while time.time() < deadline:
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    text = app.screen.query_one("#preview-body").content.plain
                except Exception:
                    continue
                if item.title in text:
                    break
        return text

    return asyncio.run(go())


ITEM = HotItem(
    qid="2109172404547228699",
    title="如何看待蔡磊进入渐冻症终末期？",
    heat="709 万热度",
    answers=145,
    excerpt="蔡磊已进入渐冻症终末期，其妻子称没办法接受他现在的样子。",
    image_url="https://picx.zhimg.com/v2-abc_720w.webp",
)


def test_preview_shows_meta_and_excerpt(monkeypatch: pytest.MonkeyPatch) -> None:
    # 50 列宽的预览区放不下 38 字符的 URL，这里用正常终端宽度
    text = run_preview(ITEM, Config(), monkeypatch, size=(100, 50))
    assert "709 万热度" in text
    assert "145 回答" in text
    assert "蔡磊已进入渐冻症终末期" in text
    assert "zhihu.com/question/2109172404547228699" in text


def test_preview_truncates_long_url_on_narrow_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """窄屏放不下就截断（带省略号），不要把整行折成两段。"""
    text = run_preview(ITEM, Config(), monkeypatch, size=(79, 50))
    assert "zhihu.com/question/2109" in text
    assert "2109172404547228699" not in text
    assert "…" in text


def test_preview_hints_when_terminal_lacks_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试环境是 dumb 终端：不应该画半块图，而是提示按 o 打开。"""
    monkeypatch.setattr("zhtui.ui.home.inline.detect", lambda: None)
    text = run_preview(ITEM, Config(), monkeypatch)
    assert "不支持内联图片" in text
    assert "按 o 打开" in text
    assert "▀" not in text


def test_preview_without_image(monkeypatch: pytest.MonkeyPatch) -> None:
    item = HotItem(qid="2", title="标题二", heat="1 万热度")
    monkeypatch.setattr("zhtui.ui.home.inline.detect", lambda: None)
    text = run_preview(item, Config(), monkeypatch)
    assert "标题二" in text
    assert "不支持内联图片" not in text


# ---- 鼠标：悬浮预览 / 点击看图 ----

TWO_ITEMS = [
    HotItem(qid="1", title="第一条标题", heat="1 万热度"),
    HotItem(qid="2", title="第二条标题", heat="2 万热度"),
]


def test_hover_previews_hovered_item(monkeypatch: pytest.MonkeyPatch) -> None:
    from textual.widgets import ListItem

    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: TWO_ITEMS)
    monkeypatch.setattr("zhtui.ui.home.inline.detect", lambda: None)

    async def go() -> tuple[str, str]:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            await pilot.press("2")  # 切到热榜
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-hot").children:
                    break
            await asyncio.sleep(0.6)  # 等鼠标接管生效
            items = list(app.screen.query("#list-hot ListItem"))
            # 第一次移动只作为位置基准，第二次才真正触发悬停选中
            await pilot.hover(items[0])
            await pilot.pause()
            await pilot.hover(items[1])
            await pilot.pause()
            hovered = app.screen.query_one("#preview-body").content.plain
            selected = app.screen.query_one("#list-hot").index
        return hovered, selected

    hovered, selected = asyncio.run(go())
    assert "第二条标题" in hovered
    assert selected == 1, "悬停应同步移动高亮，避免预览与选中不一致"


def test_open_image_action(monkeypatch: pytest.MonkeyPatch) -> None:
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [ITEM])
    monkeypatch.setattr("zhtui.ui.home.inline.detect", lambda: None)

    async def go() -> list[str]:
        opened: list[str] = []
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            await pilot.press("2")  # 切到热榜
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-hot").children:
                    break
            app.open_url = lambda url: opened.append(url)  # type: ignore[method-assign]
            app.screen.action_open_image()
        return opened

    assert asyncio.run(go()) == [ITEM.image_url]
