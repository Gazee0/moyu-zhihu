"""右侧预览：标题、统计、摘要、图片提示。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import HotItem
from zhtui.config import Config
from zhtui.session import Session


def run_preview(item: HotItem, config: Config, monkeypatch, timeout: float = 4.0) -> str:
    from zhtui.app import ZhtuiApp

    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [item])

    async def go():
        app = ZhtuiApp(config=config, session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        text = ""
        async with app.run_test(size=(79, 50)) as pilot:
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
    text = run_preview(ITEM, Config(), monkeypatch)
    assert "709 万热度" in text
    assert "145 回答" in text
    assert "蔡磊已进入渐冻症终末期" in text
    assert "zhihu.com/question/2109172404547228699" in text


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
