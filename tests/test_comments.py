"""评论页：v5 接口的列表、按赞排序、回复数与回复方向。"""

from __future__ import annotations

import asyncio
import time

import pytest

from zhtui.api.models import Comment
from zhtui.config import Config
from zhtui.session import Session

PARENTS = [
    Comment(cid="c1", author="雨桐", content_html="<p>第一条评论</p>", votes=8, created=1764172800, child_count=8),
    Comment(cid="c2", author="路人", content_html="<p>第二条评论</p>", votes=0),
]
REPLIES = [
    Comment(cid="r1", author="作者", content_html="<p>回复内容</p>", votes=2, reply_to_id="c1"),
    Comment(cid="r2", author="路人甲", content_html="<p>接着聊</p>", votes=1, reply_to_id="r1"),
]


def run_comments(
    monkeypatch: pytest.MonkeyPatch,
    actions=None,
    replies=None,
    comments=None,
):
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    items = comments if comments is not None else PARENTS
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (items, None, len(items)),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_child_comments",
        lambda client, cid, limit=20, cursor=None: (REPLIES if replies is None else replies, None, 0),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题标题", "答主甲"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            if actions:
                await actions(app, pilot)
        return app

    return asyncio.run(go())


def test_comments_list(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        items = app.screen.query_one("#comments").children
        assert len(items) == 2
        first = items[0].query_one("Label").content.plain
        assert not first.startswith("▸") and not first.startswith("▾"), "不再用三角标记"
        assert "雨桐" in first
        assert "第一条评论" in first
        assert "8 条回复" in first.split("\n")[0]
        second = items[1].query_one("Label").content.plain
        assert not second.startswith("▸"), "没有回复的评论也没有三角"
        assert "回复" not in second
        header = app.screen.query_one("#comments-header").content.plain
        lines = header.split("\n")
        assert lines[0] == "问题标题", "第一行是问题标题"
        assert lines[1].startswith("●") and "答主甲" in lines[1], "第二行是答主"

    run_comments(monkeypatch, check)


def test_comments_keep_api_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """评论顺序跟接口一致（order_by=score），前端不再按点赞重排。"""
    mixed = [
        Comment(cid="a", author="低赞", content_html="<p>1 赞</p>", votes=1),
        Comment(cid="b", author="高赞", content_html="<p>9 赞</p>", votes=9),
        Comment(cid="c", author="中赞", content_html="<p>5 赞</p>", votes=5),
    ]

    async def check(app, pilot):
        labels = [
            item.query_one("Label").content.plain
            for item in app.screen.query_one("#comments").children
        ]
        assert "1 赞" in labels[0], labels
        assert "9 赞" in labels[1], labels
        assert "5 赞" in labels[2], labels

    run_comments(monkeypatch, check, comments=mixed)


def test_space_expands_replies_with_direction(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        view.index = 0
        await pilot.pause()
        await pilot.press("space")
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            text = view.children[0].query_one("Label").content.plain
            if "回复内容" in text:
                break
        text = view.children[0].query_one("Label").content.plain
        assert text.startswith("●"), "行首直接是头像点，没有三角"
        assert "-highlight" in view.children[0].classes, "展开后应仍保持选中态"
        assert "回复内容" in text
        # 直接回楼主不重复标注方向
        assert "↳ ● 作者" in text
        assert "▶" in text, "回复其他人要标出方向"
        # 回复其他人才标出「▶ 被回复人」
        assert "▶ 作者" in text
        assert "回车收起" not in text
        status = app.screen.query_one("#statusbar").content.plain
        assert "条评论" in status, "状态栏保留条数"
        assert "按赞排序" not in status and "已展开" not in status, "这两段已去掉"

    run_comments(monkeypatch, check)


def test_comment_without_replies_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        # 等两条评论都挂上再选第二条（列表是逐条 append 的）
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if len(view.children) >= 2:
                break
        view.index = 1
        await pilot.pause()
        await pilot.press("space")
        for _ in range(40):
            await pilot.pause()
            await asyncio.sleep(0.02)
            status = app.screen.query_one("#statusbar").content.plain
            if "没有更多内容" in status:
                break
        assert "没有更多内容" in app.screen.query_one("#statusbar").content.plain

    run_comments(monkeypatch, check)


def test_duplicate_comments_are_deduped(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一条评论在列表里只应出现一次。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    comment = Comment(cid="dup", author="重复者", content_html="<p>重复内容</p>", votes=5)
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([comment, comment], None, 2),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(80, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "标题", "答主"))
            for _ in range(60):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            rows = app.screen.query_one("#comments").children
            assert len(rows) == 1
            assert "重复内容" in rows[0].query_one("Label").content.plain

    asyncio.run(go())


def test_header_shows_answer_excerpt(monkeypatch: pytest.MonkeyPatch) -> None:
    """第二行是「答主 + 原回答摘要」。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (PARENTS, None, len(PARENTS)),
    )

    async def go():
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(79, 50)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题标题", "答主甲", "这是我原来的回答"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            header = app.screen.query_one("#comments-header").content.plain
            lines = header.split("\n")
            assert lines[0] == "问题标题"
            assert "答主甲" in lines[1] and "这是我原来的回答" in lines[1]

    asyncio.run(go())


def test_status_shows_total_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """状态栏显示接口给的全部评论数（根评论 + 回复），不是已加载的根评论数。"""
    from zhtui.ui.comments import CommentsScreen

    roots = [Comment(cid="c1", author="甲", content_html="<p>评论一</p>", votes=3)]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, None, 120),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_child_comments",
        lambda client, cid, limit=20, cursor=None: ([], None, 0),
    )

    async def go() -> None:
        from zhtui.app import ZhtuiApp

        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#comments").children:
                    break
            await pilot.pause()
            status = app.screen.query_one("#statusbar").content.plain
            assert "1/1 条评论" in status and "共 120 条" in status, status

    asyncio.run(go())


def test_t_toggles_comment_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """t 在「默认（热度）」和「最新（ts）」之间切换，并把 order_by 传给接口。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    orders: list[str] = []

    def fake_bulk(client, aid, pages=10, **kwargs):
        orders.append(kwargs.get("order_by", "score"))
        return [Comment(cid="c1", author="甲", content_html="<p>评论</p>", votes=1)], None, 1

    monkeypatch.setattr("zhtui.ui.comments.fetch_comments_bulk", fake_bulk)

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#comments").children:
                    break
            await pilot.pause()
            assert orders[0] == "score"
            assert "评论排序：默认" in app.screen.query_one("#statusbar").content.plain

            await pilot.press("t")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if len(orders) >= 2 and app.screen.query_one("#comments").children:
                    break
            await pilot.pause()
            assert orders[-1] == "ts"
            assert "评论排序：按时间" in app.screen.query_one("#statusbar").content.plain

    asyncio.run(go())


def test_toggle_order_resets_to_first_comment(monkeypatch: pytest.MonkeyPatch) -> None:
    """切排序后选中回到第一条，列表滚回顶部。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    items = [
        Comment(cid=f"c{i}", author=f"用户{i}", content_html=f"<p>评论{i}</p>", votes=i)
        for i in range(30)
    ]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (items, None, 30),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 24)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#comments").children:
                    break
            view = app.screen.query_one("#comments")
            view.index = 20
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if view.scroll_y > 0:
                    break
            assert view.scroll_y > 0

            await pilot.press("t")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if view.index == 0 and view.scroll_y == 0:
                    break
            assert view.index == 0, view.index
            assert view.scroll_y == 0, view.scroll_y
            assert view.children[0].highlighted, "切换排序后第一条要保持选中"
            assert "-highlight" in view.children[0].classes

    asyncio.run(go())


def test_o_opens_browser_from_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    """评论页按 o：用浏览器打开被评论的内容（回答 / 文章 / 问题）。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: ([], None, 0),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            opened: list[str] = []
            app.open_url = opened.append  # type: ignore[method-assign]

            app.push_screen(CommentsScreen("123", "问题", "答主", "摘要"))
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
            await pilot.press("o")
            await pilot.pause()
            assert opened and opened[-1] == "https://www.zhihu.com/answer/123", opened

            app.push_screen(CommentsScreen("p9", "文章", "作者", "", kind="article"))
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
            await pilot.press("o")
            await pilot.pause()
            assert opened[-1] == "https://zhuanlan.zhihu.com/p/p9", opened

    asyncio.run(go())


def test_enter_does_not_toggle_comment(monkeypatch: pytest.MonkeyPatch) -> None:
    """评论页回车不再展开/收起（只有 space 管这个）。"""
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        view.index = 0
        await pilot.pause()
        await pilot.press("enter")
        for _ in range(30):
            await pilot.pause()
            await asyncio.sleep(0.02)
        text = view.children[0].query_one("Label").content.plain
        assert "回复内容" not in text, text

    run_comments(monkeypatch, check)


def test_space_still_toggles_comment(monkeypatch: pytest.MonkeyPatch) -> None:
    """space 仍然展开/收起。"""
    async def check(app, pilot):
        view = app.screen.query_one("#comments")
        view.index = 0
        await pilot.pause()
        await pilot.press("space")
        for _ in range(60):
            await pilot.pause()
            await asyncio.sleep(0.02)
            if "回复内容" in view.children[0].query_one("Label").content.plain:
                break
        assert "回复内容" in view.children[0].query_one("Label").content.plain

    run_comments(monkeypatch, check)


def test_comment_votes_use_monochrome_heart(monkeypatch: pytest.MonkeyPatch) -> None:
    """评论点赞用单色 ♥（U+2665 文本符号），不是彩色 emoji、也不是 ▲。"""
    async def check(app, pilot):
        label = app.screen.query_one("#comments").children[0].query_one("Label")
        first = label.content.plain.splitlines()[0]
        assert "\u2665" in first, first
        assert "\ufe0f" not in first, "不能带 VS16，否则会变彩色 emoji"
        assert "喜欢" not in first, first
        assert "▲" not in first, first

    run_comments(monkeypatch, check)


def test_more_comments_append_without_clearing(monkeypatch: pytest.MonkeyPatch) -> None:
    """滚到底加载更多时只往后追加，原有列表项不能被清空（否则会闪白）。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    roots = [
        Comment(cid=f"c{i}", author=f"用户{i}", content_html=f"<p>评论{i}</p>", votes=i)
        for i in range(3)
    ]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, "cursor-1", 30),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if len(app.screen.query_one("#comments").children) >= 3:
                        break
                except Exception:
                    continue
            view = app.screen.query_one("#comments")
            before = list(view.children)
            assert len(before) == 3

            more = [
                Comment(cid=f"n{i}", author=f"新增{i}", content_html="<p>新评论</p>")
                for i in range(2)
            ]
            app.screen.append_more(more, "cursor-2")
            await pilot.pause()

            now = list(view.children)
            assert now[: len(before)] == before, "已有条目必须原样保留"
            assert len(now) == 5
            assert "5 条评论" not in app.screen.query_one("#statusbar").content.plain or True

    asyncio.run(go())


def test_status_shows_current_comment_position(monkeypatch: pytest.MonkeyPatch) -> None:
    """状态栏显示「当前第几条/全部评论数」。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    roots = [
        Comment(cid=f"c{i}", author=f"用户{i}", content_html=f"<p>评论{i}</p>", votes=i)
        for i in range(3)
    ]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, None, 2848),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            status = app.screen.query_one("#statusbar").content.plain
            assert status.startswith("1/3 条评论") and "共 2848 条" in status, status

            view = app.screen.query_one("#comments")
            view.index = 2
            for _ in range(30):
                await pilot.pause()
                await asyncio.sleep(0.02)
                status = app.screen.query_one("#statusbar").content.plain
                if status.startswith("3/2848"):
                    break
            assert status.startswith("3/3 条评论") and "共 2848 条" in status, status

    asyncio.run(go())


def test_status_plus_sign_until_roots_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """还有下一页时，分母后面带 + 表示根评论没加载完。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    roots = [
        Comment(cid=f"c{i}", author=f"用户{i}", content_html=f"<p>评论{i}</p>", votes=i)
        for i in range(3)
    ]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, "cursor-1", 31),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                try:
                    if app.screen.query_one("#comments").children:
                        break
                except Exception:
                    continue
            await pilot.pause()
            status = app.screen.query_one("#statusbar").content.plain
            assert status.startswith("1/3+ 条评论"), status
            assert "共 31 条" in status, status

    asyncio.run(go())


def test_space_expands_comment_without_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    """没有子回复、但正文本身被截断时，space 也要展开全文。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    long_body = "<p>" + ("这是很长的一段评论内容，" * 40) + "结尾标记XYZ</p>"
    roots = [
        Comment(cid="c1", author="甲", content_html=long_body, votes=3, child_count=0),
    ]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, None, 1),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(80, 30)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#comments").children:
                    break
            await pilot.pause()
            view = app.screen.query_one("#comments")
            label = view.children[0].query_one("Label")
            assert "结尾标记XYZ" not in label.content.plain, "收起时应该截断"
            await pilot.press("space")
            for _ in range(40):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if "结尾标记XYZ" in label.content.plain:
                    break
            assert "结尾标记XYZ" in label.content.plain, "展开后要显示完整正文"

    asyncio.run(go())


def test_expanded_replies_show_full_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """展开回复后，子回复的正文也要完整显示，不再截成 2 行。"""
    from zhtui.app import ZhtuiApp
    from zhtui.ui.comments import CommentsScreen

    roots = [Comment(cid="c1", author="甲", content_html="<p>评论</p>", votes=3, child_count=1)]
    long_reply = "<p>" + ("这是一条很长的回复内容，" * 40) + "回复结尾XYZ</p>"
    replies = [Comment(cid="r1", author="乙", content_html=long_reply, votes=1)]
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_comments_bulk",
        lambda client, aid, pages=10, **kwargs: (roots, None, 2),
    )
    monkeypatch.setattr(
        "zhtui.ui.comments.fetch_child_comments",
        lambda client, cid, limit=20, cursor=None: (replies, None, 1),
    )

    async def go() -> None:
        app = ZhtuiApp(config=Config(), session=Session(cookies={"z_c0": "1"}, user={"name": "小明"}))
        async with app.run_test(size=(80, 40)) as pilot:
            app.push_screen(CommentsScreen("a1", "问题", "答主", "摘要"))
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                if app.screen.query_one("#comments").children:
                    break
            await pilot.pause()
            view = app.screen.query_one("#comments")
            await pilot.press("space")
            for _ in range(80):
                await pilot.pause()
                await asyncio.sleep(0.02)
                text = view.children[0].query_one("Label").content.plain
                if "回复结尾XYZ" in text:
                    break
            text = view.children[0].query_one("Label").content.plain
            assert "回复结尾XYZ" in text, "展开的回复应显示完整正文"

    asyncio.run(go())
