"""主屏布局：热榜左右两列各占一半。"""

from __future__ import annotations

import asyncio

import pytest

from zhtui.api.models import HotItem
from zhtui.app import ZhtuiApp
from zhtui.config import Config
from zhtui.session import Session

HOT = [HotItem(qid=str(i), title=f"热榜问题 {i}", heat=f"{i}000 万热度") for i in range(1, 6)]


def check_split(monkeypatch: pytest.MonkeyPatch, size: tuple[int, int], half: int) -> None:
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: list(HOT))

    async def go() -> None:
        app = ZhtuiApp(
            config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "测试"})
        )
        async with app.run_test(size=size) as pilot:
            await pilot.press("3")  # 切到热榜
            for _ in range(150):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#list-hot").children:
                    break
            await pilot.pause()

            view = app.screen.query_one("#list-hot")
            preview = app.screen.query_one("#preview")
            assert view.region.width == half, "左列应占一半"
            assert preview.region.width == half, "右列应占一半（1 格分隔线算在右列里）"
            assert preview.region.x == half, "分隔线应落在正中"

    asyncio.run(go())


def test_hot_columns_share_width_evenly(monkeypatch: pytest.MonkeyPatch) -> None:
    check_split(monkeypatch, (100, 30), 50)


def test_narrow_screen_keeps_even_split(monkeypatch: pytest.MonkeyPatch) -> None:
    check_split(monkeypatch, (80, 24), 40)


LONG_TITLES = [
    ("一朋友借 6 万块 10 年不还，我现在讨要，他会觉得我不仗义吗？", "147 万热度"),
    ("模特七海发博表示「我的脸已经成 AI 短剧里的赛博恶役」，AI 融脸为什么维权难？", "79 万热度"),
    ("两个人随便吃点就是一百多，为什么现在的烧烤这么贵", "73 万热度"),
    (
        "美股三大指数收涨，纳指涨超 2%，Anthropic 涨近 11%，如何解读这波行情？大家觉得能撑多久？",
        "69 万热度",
    ),
    ("有什么很震撼的哲学理论？", "65 万热度"),
    (
        "如何看待济南医保官方视频号工作人员误以为直播结束，骂咨询者脑子有病，医保局回应已批评教育并要求道歉？",
        "58 万热度",
    ),
]


def test_hot_rows_never_gain_blank_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    """标题贴边时也不能被 Label 撑出空白行（看起来像标题/热度跳过了一行）。"""
    from rich.cells import cell_len

    items = [HotItem(qid=str(i), title=t, heat=h) for i, (t, h) in enumerate(LONG_TITLES, 1)]
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: items)
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )

    async def wait(pilot, predicate, rounds: int = 200) -> None:
        for _ in range(rounds):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if predicate():
                return
        raise AssertionError("等待界面稳定超时")

    def check(app: ZhtuiApp) -> None:
        view = app.screen.query_one("#list-hot")
        assert len(view.children) == len(items)
        for i, child in enumerate(view.children, 1):
            label = child.query_one("Label")
            lines = label.content.plain.split("\n")
            # 高度必须等于内容行数：多出来的一行就是 nowrap 溢出的幽灵行
            assert child.size.height == len(lines), (
                f"第 {i} 条高 {child.size.height} 行，但内容只有 {len(lines)} 行：{lines!r}"
            )
            for line in lines:
                assert line.strip(), f"第 {i} 条出现了空白行：{lines!r}"
                assert cell_len(line) <= label.size.width, (
                    f"第 {i} 条有一行宽 {cell_len(line)} 格，超过 Label 的 {label.size.width} 格：{line!r}"
                )
            # 热度独占一行，且紧挨着标题（中间不能隔空行）
            assert lines[-1].strip() == items[i - 1].heat, f"第 {i} 条热度应单独占一行：{lines!r}"

    async def go() -> None:
        app = ZhtuiApp(
            config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"})
        )
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("3")
            await wait(
                pilot,
                lambda: len(app.screen.query_one("#list-hot").children) == len(items)
                and app.screen.query_one("#list-hot").children[0].size.height > 0,
            )
            check(app)

            # 来回改窗口宽度：每次都要按新宽度重排，且不能出现幽灵空行
            seen: set[str] = set()
            for width in (110, 96, 84, 120, 76):
                await pilot.resize_terminal(width, 30)
                await asyncio.sleep(0.7)
                await wait(pilot, lambda w=width: app.screen.size.width == w)
                check(app)
                seen.add(app.screen.query_one("#list-hot").children[0].query_one("Label").content.plain)
            assert len(seen) >= 3, f"窗口宽度变化后列表文字应重新折行，实际只有 {len(seen)} 种"

    asyncio.run(go())
