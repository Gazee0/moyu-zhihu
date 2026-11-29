"""主屏：左侧列表 + 右侧预览，支持热榜（1）与推荐（2）两个数据源。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rich.cells import cell_len
from rich.style import Style
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_hot, fetch_moments, fetch_recommend
from ..api.models import Answer, Author, FeedItem, HotItem, Moment, format_count
from ..render import html as html_render
from ..render import images, inline
from . import palette
from .article import ArticleScreen
from .avatar import avatar
from .shortcuts import ShortcutBar
from .common import PageMixin, fmt_clock
from .reader import ReaderScreen
from .textfit import clip_display_lines, split_two_lines

FEED_INITIAL_PAGES = 2   # 首屏/刷新一次拉两页：一页只有 6 条，铺不满窗口

THUMB_WIDTH = 32      # 缩略图最大列数
THUMB_MAX_ROWS = 9    # 缩略图最大行数


@dataclass(slots=True)
class Row:
    """列表行与预览的统一视图模型，热榜和推荐都归一到这里。"""

    key: str
    title: str
    action: str = ""          # 关注流的「XX 赞同了回答」，显示在标题上方
    list_meta: str = ""       # 列表第三行
    info: str = ""            # 预览里的统计行
    excerpt: str = ""
    image_url: str = ""
    qid: str = ""
    author: str = ""
    kind: str = "hot"         # hot | answer | article
    url: str = ""
    hint: str = ""
    content_html: str = ""
    aid: str = ""             # 推荐里的回答 id（进阅读页时用来置顶）
    item_id: str = ""         # 推荐条目的 id（回答或文章）
    votes: int = 0
    comments: int = 0
    created: int = 0


def row_from_hot(item: HotItem) -> Row:
    info = []
    if item.heat:
        info.append(item.heat)
    if item.answers:
        info.append(f"{format_count(item.answers)} 回答")
    if item.followers:
        info.append(f"{format_count(item.followers)} 关注")
    return Row(
        key=f"hot:{item.qid}",
        title=item.title,
        list_meta=item.heat,
        info="  ".join(info),
        excerpt=item.excerpt,
        image_url=item.image_url,
        qid=item.qid,
        kind="hot",
        url=f"zhihu.com/question/{item.qid}",
        hint="Enter 查看回答",
    )


def row_from_moment(moment: Moment) -> Row:
    # 关注流的接口不返回收藏数，这里只显示赞同/评论/日期
    info = [f"▲{format_count(moment.votes)}", f"评论{format_count(moment.comments)}"]
    if moment.created:
        info.append(datetime.fromtimestamp(moment.created).strftime("%Y-%m-%d"))
    return Row(
        key=f"moment:{moment.moment_id}",
        title=moment.title,
        action=moment.action,
        list_meta=moment.action,
        info="  ".join(info),
        excerpt=moment.excerpt,
        qid=moment.qid,
        author=moment.author,
        kind=moment.kind,
        url=moment.url,
        hint="Enter 阅读",
        content_html=moment.content_html,
        aid=moment.item_id if moment.kind == "answer" else "",
        item_id=moment.item_id,
        votes=moment.votes,
        comments=moment.comments,
        created=moment.created,
    )


def row_from_feed(item: FeedItem) -> Row:
    info = [
        f"▲{format_count(item.votes)}",
        f"收藏{format_count(item.favlists)}",
        f"评论{format_count(item.comments)}",
    ]
    if item.created:
        info.append(datetime.fromtimestamp(item.created).strftime("%Y-%m-%d"))
    meta = f"{item.author}  ▲{format_count(item.votes)}"
    return Row(
        key=item.key,
        title=item.title,
        list_meta=meta,
        info="  ".join(info),
        excerpt=item.excerpt,
        image_url=item.image_url,
        qid=item.qid,
        author=item.author,
        kind=item.kind,
        url=item.url,
        hint="Enter 阅读",
        content_html=item.content_html,
        aid=item.item_id if item.kind == "answer" else "",
        item_id=item.item_id,
        votes=item.votes,
        comments=item.comments,
        created=item.created,
    )


class HomeScreen(PageMixin, Screen):
    BINDINGS = [
        ("q", "app.quit", "退出"),
        ("question_mark", "app.help", "帮助"),
        Binding("1", "tab_follow", "关注", show=False),
        Binding("2", "tab_feed", "推荐", show=False),
        Binding("3", "tab_hot", "热榜", show=False),
        ("r", "reload", "刷新"),
        Binding("R", "reload", show=False),   # 大写 R（开着大写锁/按住 Shift）也认
        ("space", "toggle", "展开"),
        Binding("enter", "open", "打开", priority=True, key_display="⏎"),
        ("s", "app.settings", "设置"),
        Binding("o", "open_browser", "浏览器", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.mode = "feed"
        self.hot_rows: list[Row] = []
        self.feed_rows: list[Row] = []
        self.follow_rows: list[Row] = []
        self.feed_next: str | None = None
        self.follow_next: str | None = None
        self.feed_keys: set[str] = set()
        self.follow_keys: set[str] = set()
        # 三个标签各自记住自己的选中位置，互不影响
        self.selection: dict[str, int] = {"follow": 0, "feed": 0, "hot": 0}
        # 每个列表是按多宽排的版；宽度没变就不用重建（切标签不该闪）
        self._built_width: dict[str, int] = {"follow": -1, "feed": -1, "hot": -1}
        self.feed_expanded: set[str] = set()
        self.busy = False
        self._preview_seq = 0
        self._image_timer = None
        self._tab_hits: list[tuple[int, int, str]] = []
        self._mouse_ready = False
        self._last_mouse: tuple[int, int] | None = None
        self._protocol = inline.detect()
        self._image_cls = _image_class(self._protocol)

    def view(self, mode: str | None = None) -> ListView:
        return self.query_one(f"#list-{mode or self.mode}", ListView)

    def rows_of(self, mode: str) -> list[Row]:
        return {"follow": self.follow_rows, "hot": self.hot_rows}.get(mode, self.feed_rows)

    @property
    def rows(self) -> list[Row]:
        return self.rows_of(self.mode)

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Horizontal(id="tabbar"):
            yield Static(id="tabs")
            yield Static("未登录", id="who")
        yield Static("", classes="gap")
        with Horizontal(id="main"):
            yield ListView(id="list-feed")
            yield ListView(id="list-hot")
            yield ListView(id="list-follow")
            with Vertical(id="preview"):
                with VerticalScroll(id="preview-scroll"):
                    yield Static(id="preview-body")
                if self._image_cls is not None:
                    yield self._image_cls(id="preview-image")
                    yield Static("▸ 点击查看原图", id="image-hint")
        yield Static("", classes="gap")
        yield Static(id="statusbar")
        yield ShortcutBar()

    def on_mount(self) -> None:
        self.show_identity()
        self.render_tabs()
        # 启动瞬间终端可能送来一个合成的鼠标位置事件，等一下再接管
        self.set_timer(0.5, lambda: setattr(self, "_mouse_ready", True))
        if self.app.session:
            self.add_class("feed-mode")
            self.call_after_refresh(lambda: self.view("feed").focus())
            self.load_feed(pages=FEED_INITIAL_PAGES)
        else:
            self.show_guest()

    # ---- 顶栏 / 标签 ----

    def show_identity(self) -> None:
        session = self.app.session
        who = self.query_one("#who", Static)
        who.update(Text(f"● {session.name}", style="dim") if session else Text("未登录", style="dim"))

    def show_guest(self) -> None:
        """未登录时的主屏：不请求接口，引导去设置里登录。"""
        self.remove_class("feed-mode")
        self.query_one("#list-follow", ListView).clear()
        self.query_one("#list-feed", ListView).clear()
        self.query_one("#list-hot", ListView).clear()
        self.hide_image()
        body = Text()
        body.append("未登录\n\n", style=f"bold {palette.title(self.app)}")
        body.append("按 s 打开设置 → 登录：\n", style=palette.body(self.app))
        body.append("  b 从浏览器读取 Cookie\n", style=palette.body(self.app))
        body.append("  c 粘贴 Cookie\n", style=palette.body(self.app))
        self.query_one("#preview-body", Static).update(body)
        self.set_status("未登录  按 s 登录")

    def render_tabs(self) -> None:
        tabs = Text()
        # 选中的标签只用反白底色，不加粗
        feed_style = "reverse" if self.mode == "feed" else "dim"
        hot_style = "reverse" if self.mode == "hot" else "dim"
        self._tab_hits = []
        follow_style = "reverse" if self.mode == "follow" else "dim"
        for label, mode, style in (
            (" 1 关注 ", "follow", follow_style),
            ("   ", "", None),
            (" 2 推荐 ", "feed", feed_style),
            ("   ", "", None),
            (" 3 热榜 ", "hot", hot_style),
        ):
            if not mode:
                tabs.append(label)
                continue
            start = cell_len(tabs.plain)
            tabs.append(label, style=style)
            self._tab_hits.append((start, cell_len(tabs.plain), mode))
        self.query_one("#tabs", Static).update(tabs)


    def refresh_status(self) -> None:
        """切标签/刷新后状态栏跟着当前数据源走。"""
        label = {"follow": "关注", "feed": "推荐", "hot": "热榜"}[self.mode]
        self.set_status(f"{label} {len(self.rows)} 条  更新于 {fmt_clock()}")

    # ---- 数据：热榜 ----

    @work(thread=True, exclusive=True, group="hot")
    def load_hot(self) -> None:
        self.busy = True
        self.post(self.set_status, "加载中…")
        self.post(self.show_message, Text("加载中…", style="dim"))
        try:
            items = fetch_hot(self.app.api, limit=50)
        except AuthError:
            self.post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self.post(self.fail_with_hint, f"触发了知乎风控：{exc}", "稍后再试，或按 l 重新登录")
            return
        except ApiError as exc:
            self.post(self.fail_with_hint, f"加载失败：{exc}", "按 r 重试")
            return
        self.post(self.apply_hot, [row_from_hot(i) for i in items])

    def apply_hot(self, rows: list[Row]) -> None:
        self.busy = False
        self.hot_rows = rows
        if self.mode != "hot":
            return
        if not rows:
            self.view("hot").clear()
            self.show_message(Text("热榜是空的，按 r 重试", style="dim"))
            self.set_status("热榜为空")
            return
        self.remove_class("feed-mode")
        self.fill_rows("hot", select=self.selection["hot"])
        self.set_status(f"热榜 {len(rows)} 条  更新于 {fmt_clock()}")

    # ---- 数据：关注 ----

    @work(thread=True, group="moments")
    def load_moments(self, next_url: str | None = None, pages: int = 1) -> None:
        self.busy = True
        self.post(self.set_status, "加载中…")
        if not self.follow_rows:
            self.post(self.show_message, Text("加载中…", style="dim"))
        cursor = next_url
        for page in range(max(1, pages)):
            try:
                items, cursor = fetch_moments(self.app.api, next_url=cursor, limit=10)
            except AuthError:
                self.post(self.app.require_login)
                return
            except RiskBlocked as exc:
                self.post(self.fail_with_hint, f"触发了知乎风控：{exc}", "稍后再试，或按 l 重新登录")
                return
            except ApiError as exc:
                self.post(self.fail_with_hint, f"加载失败：{exc}", "按 r 重试")
                return
            more_pending = page + 1 < max(1, pages) and bool(cursor)
            self.post(
                self.apply_moments,
                [row_from_moment(item) for item in items],
                cursor,
                page > 0 or next_url is not None,
                more_pending,
            )
            if not cursor:
                return

    def apply_moments(
        self,
        rows: list[Row],
        next_url: str | None,
        append: bool,
        more_pending: bool = False,
    ) -> None:
        self.busy = more_pending
        self.follow_next = next_url
        added: list[Row] = []
        for row in rows:
            if row.key in self.follow_keys:
                continue
            self.follow_keys.add(row.key)
            added.append(row)
        if not append:
            self.follow_rows = added
        else:
            self.follow_rows.extend(added)
        if self.mode != "follow":
            return
        if not self.follow_rows:
            self.view("follow").clear()
            self.show_message(Text("关注流是空的，按 r 重试", style="dim"))
            self.set_status("关注为空")
            return
        view = self.view("follow")
        if append and view.children:
            self.append_rows("follow", added)
        else:
            self.fill_rows("follow", select=self.selection["follow"])
        self.set_status(f"关注 {len(self.follow_rows)} 条  更新于 {fmt_clock()}")

    # ---- 数据：推荐 ----

    @work(thread=True, group="feed")
    def load_feed(self, next_url: str | None = None, pages: int = 1) -> None:
        """拉推荐。pages>1 用于首屏/刷新：第一页先上屏，第二页到了再追加。"""
        self.busy = True
        self.post(self.set_status, "加载中…")
        if not self.feed_rows:
            self.post(self.show_message, Text("加载中…", style="dim"))

        total_pages = max(1, pages)
        cursor = next_url
        for page in range(total_pages):
            try:
                items, cursor = fetch_recommend(self.app.api, next_url=cursor, limit=10)
            except AuthError:
                self.post(self.app.require_login)
                return
            except RiskBlocked as exc:
                self.post(self.fail_with_hint, f"触发了知乎风控：{exc}", "稍后再试，或按 l 重新登录")
                return
            except ApiError as exc:
                self.post(self.fail_with_hint, f"加载失败：{exc}", "按 r 重试")
                return

            # 后面还有页要拉时保持 busy，避免用户滚到底又触发一次续页
            more_pending = page + 1 < total_pages and bool(cursor)
            self.post(
                self.apply_feed,
                [row_from_feed(item) for item in items],
                cursor,
                page > 0 or next_url is not None,
                more_pending,
            )
            if not cursor:
                return

    def apply_feed(
        self,
        rows: list[Row],
        next_url: str | None,
        append: bool,
        more_pending: bool = False,
    ) -> None:
        self.busy = more_pending
        self.feed_next = next_url
        added: list[Row] = []
        for row in rows:
            if row.key in self.feed_keys:
                continue
            self.feed_keys.add(row.key)
            added.append(row)
        if not append:
            self.feed_rows = added
        else:
            self.feed_rows.extend(added)
        if self.mode != "feed":
            return
        if not self.feed_rows:
            self.view("feed").clear()
            self.show_message(Text("推荐是空的，按 r 重试", style="dim"))
            self.set_status("推荐为空")
            return
        view = self.view("feed")
        if append and view.children:
            # 续页只追加，不重建列表，选中态/竖线不会丢
            self.append_rows("feed", added)
        else:
            self.fill_rows("feed", select=self.selection["feed"])
        self.refresh_status_after_feed()

    # ---- 列表 ----

    def _restore_selection(self, mode: str, index: int, attempt: int = 0) -> None:
        if not self.is_mounted:
            return
        view = self.view(mode)
        rows = self.rows_of(mode)
        # clear()/append() 是异步的：children 数量对不上说明还在换血，下一帧再来
        if len(view.children) != len(rows) or not rows:
            if attempt < 8:
                # 用定时器而不是 call_after_refresh：列表空闲时没有刷新周期，
                # 靠刷新回调会永远等不到，竖线就一直不出现
                self.set_timer(0.01, lambda: self._restore_selection(mode, index, attempt + 1))
            return
        # 以列表"当前"选中为准：回调是上一帧排的队，期间用户可能已经移动过了，
        # 拿旧快照去覆盖会把刚落下的选中项弹回去
        if view.index is not None:
            index = view.index
        index = min(max(0, index), len(view.children) - 1)
        self._apply_highlight(mode, index)
        self.selection[mode] = index
        if mode == self.mode:
            self.update_preview(index)

    def _apply_highlight(self, mode: str, index: int) -> None:
        """走 ListView 自身的高亮流程，保证同一时刻只有一条被选中。"""
        view = self.view(mode)
        if not view.children or not self.is_mounted:
            return
        index = min(max(0, index), len(view.children) - 1)
        if view.index == index:
            # children 重建过但 index 值没变，watch_index 不会触发，先清空再设回来
            view.index = None
        view.index = index
        view.children[index].refresh(layout=True)

    def append_rows(self, mode: str, added: list[Row]) -> None:
        """把新一页追加到列表末尾，保持当前选中项与滚动位置。"""
        view = self.view(mode)
        width = self.list_width(mode)
        start = len(view.children)
        for offset, row in enumerate(added, 1):
            view.append(ListItem(Label(self._row_text(mode, start + offset, row, width))))

    def refresh_status_after_feed(self) -> None:
        self.set_status(f"推荐 {len(self.feed_rows)} 条  更新于 {fmt_clock()}")

    def _index_digits(self, mode: str) -> int:
        rows = self.rows_of(mode)
        return max(1, len(str(max(1, len(rows)))))

    def list_width(self, mode: str) -> int:
        """列表可用宽度；视图刚切显示时 size 可能还是 0，用屏宽兜底。"""
        lv = self.view(mode)
        available = lv.size.width
        if available < 20:
            available = (
                self.size.width
                if mode in ("feed", "follow")
                else max(20, int(self.size.width * 0.50))
            )
        return max(16, available - 4)

    def fill_rows(self, mode: str, select: int | None = None) -> None:
        """按当前列表宽度重排某一页的每一行（窗口变窄/变宽时会重排）。"""
        lv = self.view(mode)
        rows = self.rows_of(mode)
        keep = select if select is not None else (lv.index or 0)
        width = self.list_width(mode)
        self._built_width[mode] = width
        lv.clear()
        for index, row in enumerate(rows, 1):
            lv.append(ListItem(Label(self._row_text(mode, index, row, width))))
        if rows:
            target = min(max(0, keep or 0), len(rows) - 1)
            lv.index = target
            self.selection[mode] = target
            self._apply_highlight(mode, target)
            if mode == self.mode:
                self.update_preview(target)
            self.set_timer(0.01, lambda: self._restore_selection(mode, target))
        # 重建后条目高度可能还是上一版的值：下一帧强制重排，
        # 否则选中竖线只覆盖到第一行，看起来"漏了一行"
        self.set_timer(0.01, lambda: lv.refresh(layout=True))

    def _row_text(self, mode: str, index: int, row: Row, width: int, digits: int | None = None) -> Text:
        """推荐用卡片（标题 + 作者 + 摘要/正文），热榜用紧凑样式（标题最多两行 + 热度）。"""
        if mode in ("feed", "follow"):
            return self._card_text(index, row, width)
        return self._hot_text(index, row, width, digits or self._index_digits(mode))

    def _card_text(self, index: int, row: Row, width: int) -> Text:
        """网页版那种卡片：标题、作者、摘要；展开后直接显示全文。"""
        expanded = row.key in self.feed_expanded and bool(row.content_html)
        # 行首是序号，紧跟内容；展开态不靠三角区分：收起两行摘要，展开全文
        # 文章在标题前加个 [文章] 标记，和回答区分开
        tag = "[文章] " if row.kind == "article" else ""
        prefix = f"{index} " + tag
        indent = " " * cell_len(prefix)
        inner = width - cell_len(prefix)
        first, second = split_two_lines(row.title, inner)

        heading = palette.title(self.app)
        name, muted = palette.name(self.app), palette.body(self.app)
        text = Text()
        if row.action:
            text.append(row.action, style=muted)
            text.append("\n")
        text.append(f"{index} ", style=muted)
        if tag:
            text.append(tag, style=palette.name(self.app))
        text.append(first, style=f"bold {heading}")
        if second:
            text.append("\n")
            text.append(indent, style=muted)
            text.append(second, style=f"bold {heading}")
        # 标题 → 用户名：行距减半（x = 0 行）
        text.append("\n")

        # 作者与正文左对齐（不再缩进到标题下面）
        text.append_text(avatar(row.author or "?"))
        text.append(row.author or "匿名用户", style=f"bold {name}")
        if row.info:
            text.append("  " + row.info, style=muted)
        if row.content_html:
            text.append("  " + ("▾" if expanded else "▸"), style=muted)
        # 用户名 → 正文：同样是 0 行
        text.append("\n")

        if expanded:
            start = len(text)
            # 卡片里的正文不加粗：折叠态本来就是普通字重，展开后不该整段变粗
            body = html_render.render(row.content_html, emphasize=False)
            text.append_text(clip_display_lines(body, 200, inner))
            text.stylize(muted, start, len(text))
        else:
            # 用完整正文取前两行：excerpt 字段有时只有半行，撑不满
            # 统一取完整正文，没正文才退回 excerpt
            source = row.content_html or _escape_text(row.excerpt)
            plain = " ".join(html_render.plain(source).split())
            if plain:
                start = len(text)
                text.append_text(clip_display_lines(Text(plain), 2, inner))
                text.stylize(muted, start, len(text))
            else:
                text.append("(无内容)", style=muted)
        # 条目之间的空行交给 CSS 的 margin，选中竖线只包住内容
        return text

    def _hot_text(self, index: int, row: Row, width: int, digits: int = 2) -> Text:
        """序号 + 标题（最多两行）+ 热度（独占一行）。"""
        prefix = f"{index:>{digits}} "
        indent = " " * cell_len(prefix)
        inner = width - cell_len(prefix)
        # 热榜 Label 是 nowrap：行宽一旦超过控件宽度，Textual 会按整行宽度算高度，
        # 多撑出一条空白行（标题像被"跳过一行"）。所以这里禁止标点悬挂出头。
        first, second = split_two_lines(row.title, inner, hanging=False)

        heading = palette.title(self.app)
        muted = palette.body(self.app)
        text = Text()
        text.append(prefix, style=muted)
        text.append(first, style=heading)

        if second:
            text.append("\n")
            text.append(indent, style=muted)
            text.append(second, style=heading)

        if row.list_meta:
            meta = row.list_meta
            if cell_len(meta) > inner:
                cut = Text(meta)
                cut.truncate(inner, overflow="ellipsis")
                meta = cut.plain
            text.append("\n")
            text.append(indent, style=muted)
            text.append(meta, style=muted)
        return text

    def on_resize(self, event) -> None:
        # 窗口变化后子控件的尺寸要等一帧才更新：稍后按新宽度把已有的列表重排一遍，
        # 否则列表文字还是旧宽度，行会超出 Label 被撑出空白行
        self.set_timer(0.05, self._reflow_after_resize)
        # 布局偶尔更慢：再补一次，宽度没变时是空操作
        self.set_timer(0.3, self._reflow_after_resize)

    def _reflow_after_resize(self) -> None:
        if not self.is_mounted or not self.app.session:
            return
        for mode in ("follow", "feed", "hot"):
            if not self.rows_of(mode):
                continue
            if self._built_width.get(mode) != self.list_width(mode):
                self.fill_rows(mode, select=self.selection.get(mode, 0))

    # ---- 预览 ----

    def update_preview(self, index: int) -> None:
        rows = self.rows
        if not (0 <= index < len(rows)):
            return
        row = rows[index]
        self._preview_seq += 1
        seq = self._preview_seq
        self.hide_image()

        body = Text()
        body.append(row.title + "\n\n", style=f"bold {palette.title(self.app)}")

        body_color = palette.body(self.app)
        if row.author:
            body.append_text(avatar(row.author))
            body.append(row.author, style=f"bold {palette.name(self.app)}")
            if row.info:
                body.append("  " + row.info, style=body_color)
            body.append("\n\n")
        elif row.info:
            body.append(row.info + "\n\n", style=body_color)

        excerpt = " ".join(row.excerpt.split())
        if excerpt:
            if len(excerpt) > 140:
                excerpt = excerpt[:140].rstrip() + "…"
            body.append(excerpt + "\n\n", style=body_color)

        if row.image_url and (self._image_cls is None or self.app.config.image_mode != "thumb"):
            # 画不出缩略图时，和正文里的图片一样只留一个带下划线的 [图片 1]
            body.append(
                "[图片 1]",
                style=html_render.link_style(row.image_url) + Style(underline=True, dim=True),
            )
            body.append("\n\n")

        body.append(row.hint + "\n", style=body_color)
        url = row.url
        # 预览区有左边框 + 左右内边距，留 5 格余量，避免 URL 折行
        budget = max(12, self.query_one("#preview").size.width - 5)
        if cell_len(url) > budget:
            cut = Text(url)
            cut.truncate(budget, overflow="ellipsis")
            url = cut.plain
        body.append(url, style=f"{body_color} italic")

        self.query_one("#preview-body", Static).update(body)

        if row.image_url and self._image_cls is not None and self.app.config.image_mode == "thumb":
            if self._image_timer is not None:
                self._image_timer.stop()
            # 选中 0.25 秒后还没换走，才去下载并画图
            self._image_timer = self.set_timer(0.25, lambda: self.load_image(row.image_url, seq))

    # ---- 图片（终端图形协议） ----

    @work(thread=True, group="img")
    def load_image(self, url: str, seq: int) -> None:
        path = images.fetch(url)
        if path is None:
            return
        try:
            from PIL import Image as PILImage

            with PILImage.open(path) as raw:
                image = raw.convert("RGB")
                image.load()
        except Exception:
            return
        self.post(self.apply_image, image, seq)

    def apply_image(self, image, seq: int) -> None:
        if seq != self._preview_seq:
            return  # 已经切走
        try:
            widget = self.query_one("#preview-image")
        except Exception:
            return
        try:
            widget.image = image
            # 缩略图，不铺满：最多 32 列、9 行，跟网页版一个观感
            pane = self.query_one("#preview").size.width
            width = max(10, min(THUMB_WIDTH, pane - 2))
            from textual_image.widget import get_cell_size

            cell = get_cell_size()
            ratio = image.height / image.width if image.width else 0.5
            # 先按宽度算高度；若超过行数上限，再按高度反推宽度，保持比例不变形
            rows = round(ratio * width * cell.width / cell.height)
            if rows > THUMB_MAX_ROWS:
                rows = THUMB_MAX_ROWS
                width = max(6, round(rows * cell.height / cell.width / ratio))
            widget.styles.width = width
            widget.styles.height = max(3, rows)
            widget.styles.display = "block"
            try:
                self.query_one("#image-hint", Static).styles.display = "block"
            except Exception:
                pass
        except Exception:
            self.hide_image()

    def hide_image(self) -> None:
        try:
            widget = self.query_one("#preview-image")
        except Exception:
            return
        widget.styles.display = "none"
        widget.styles.height = 0
        widget.image = None
        try:
            self.query_one("#image-hint", Static).styles.display = "none"
        except Exception:
            pass

    def show_message(self, message: Text) -> None:
        self.query_one("#preview-body", Static).update(message)

    def fail_with_hint(self, message: str, hint: str) -> None:
        self.busy = False
        self.set_status(message, error=True)
        self.show_message(Text(f"{message}\n\n{hint}", style="dim"))

    # ---- 鼠标：悬浮预览 + 点击看图 ----

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._mouse_ready:
            return
        # 终端在启动/获得焦点时会主动报一次鼠标位置，那不是用户移动，
        # 用它只做位置基准，等真正移动了再接管选中
        position = (event.screen_x, event.screen_y)
        if self._last_mouse is None:
            self._last_mouse = position
            return
        if position == self._last_mouse:
            return
        self._last_mouse = position
        if self._over_image(event.widget):
            self.set_status("点击图片可在浏览器打开原图")
            return

        index = self._list_item_index(event.widget)
        if index is None:
            return
        # 悬停即选中：高亮和右侧预览始终一致，避免"预览是这条、高亮是那条"
        view = self.view()
        if view.index != index:
            view.index = index

    def on_click(self, event: events.Click) -> None:
        if self._click_tab(event):
            return
        if self._over_image(event.widget):
            self.action_open_image()

    def _click_tab(self, event: events.Click) -> bool:
        """点「1 关注 / 2 推荐 / 3 热榜」切标签。"""
        tabs = self.query_one("#tabs", Static)
        region = tabs.region
        if not tabs.display or not region:
            return False
        if not (region.x <= event.screen_x < region.right):
            return False
        if not (region.y <= event.screen_y < region.bottom):
            return False
        offset = event.screen_x - region.x
        for start, end, mode in self._tab_hits:
            if start <= offset < end:
                {
                    "follow": self.action_tab_follow,
                    "feed": self.action_tab_feed,
                    "hot": self.action_tab_hot,
                }[mode]()
                return True
        return False

    def _over_image(self, widget) -> bool:
        try:
            image = self.query_one("#preview-image")
        except Exception:
            return False
        node = widget
        while node is not None:
            if node is image:
                return True
            node = node.parent
        return False

    def _list_item_index(self, widget) -> int | None:
        node = widget
        while node is not None and not isinstance(node, ListItem):
            node = node.parent
        if not isinstance(node, ListItem):
            return None
        try:
            return list(self.view().children).index(node)
        except ValueError:
            return None

    # ---- 交互 ----

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        index = event.list_view.index
        if index is None:
            return
        mode = {
            "list-follow": "follow",
            "list-feed": "feed",
            "list-hot": "hot",
        }.get(event.list_view.id or "", "hot")
        self.selection[mode] = index
        if mode != self.mode:
            return
        self.update_preview(index)
        # 推荐 / 关注流滚到底自动续拉
        last = index >= len(self.rows) - 1
        if mode == "feed" and last and self.feed_next and not self.busy:
            self.load_feed(self.feed_next)
        elif mode == "follow" and last and self.follow_next and not self.busy:
            self.load_moments(self.follow_next)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self.action_open()

    def action_open(self) -> None:
        if not self.app.session:
            self.set_status("未登录  按 s 打开设置登录")
            return
        lv = self.view()
        index = lv.index or 0
        if not (0 <= index < len(self.rows)):
            return
        row = self.rows[index]
        if row.kind == "article" and row.item_id:
            self.app.push_screen(ArticleScreen(row.item_id, row.title))
            return
        if row.kind in ("hot", "answer") and row.qid:
            # 从推荐点进来的回答：置顶显示在阅读页第一条（和官网一致）
            focus = None
            if row.kind == "answer" and row.aid:
                focus = Answer(
                    aid=row.aid,
                    qid=row.qid,
                    question_title=row.title,
                    author=Author(name=row.author or "匿名用户"),
                    content_html=row.content_html,
                    votes=row.votes,
                    comments=row.comments,
                    created=row.created,
                )
            self.app.push_screen(ReaderScreen(row.qid, row.title, focus=focus))
            return
        self.app.open_url(row.url)
        self.set_status("已用浏览器打开")

    def action_toggle(self) -> None:
        """卡片展开/收起全文（推荐、关注都支持，正文已经在接口里）。"""
        if self.mode not in ("feed", "follow"):
            return
        lv = self.view()
        index = lv.index
        if index is None or not (0 <= index < len(self.rows)):
            return
        row = self.rows[index]
        if not row.content_html:
            self.set_status("这条没有正文")
            return
        if row.key in self.feed_expanded:
            self.feed_expanded.discard(row.key)
        else:
            self.feed_expanded.add(row.key)
        # 只重绘这一条，保住选中态
        width = self.list_width(self.mode)
        item = lv.children[index]
        item.query_one("Label").update(self._row_text(self.mode, index + 1, row, width))
        item.refresh(layout=True)

    def action_reload(self) -> None:
        if not self.app.session:
            self.show_guest()
            return
        # 刷新后回到第一条（用户明确要的行为）
        self.selection[self.mode] = 0
        if self.mode == "hot":
            self.load_hot()
        elif self.mode == "follow":
            self.follow_rows = []
            self.follow_keys = set()
            self.follow_next = None
            self.load_moments(pages=FEED_INITIAL_PAGES)
        else:
            self.feed_rows = []
            self.feed_keys = set()
            self.feed_next = None
            self.load_feed(pages=FEED_INITIAL_PAGES)

    def action_tab_follow(self) -> None:
        if not self.app.session:
            self.show_guest()
            return
        self.mode = "follow"
        self.add_class("follow-mode")
        self.remove_class("feed-mode")
        self.hide_image()
        self.render_tabs()
        self._sync_space_binding()
        if self.follow_rows:
            self.call_after_refresh(self._show_mode, "follow")
        else:
            self.load_moments(pages=FEED_INITIAL_PAGES)

    def action_tab_hot(self) -> None:
        if not self.app.session:
            self.show_guest()
            return
        self.mode = "hot"
        self.remove_class("feed-mode")
        self.remove_class("follow-mode")
        self.render_tabs()
        self._sync_space_binding()
        if self.hot_rows:
            # 等布局切完再排，宽度才准确
            self.call_after_refresh(self._show_mode, "hot")
        else:
            self.load_hot()

    def action_tab_feed(self) -> None:
        if not self.app.session:
            self.show_guest()
            return
        self.mode = "feed"
        self.add_class("feed-mode")
        self.remove_class("follow-mode")
        self.hide_image()
        self.render_tabs()
        self._sync_space_binding()
        if self.feed_rows:
            self.call_after_refresh(self._show_mode, "feed")
        else:
            self.load_feed(pages=FEED_INITIAL_PAGES)

    def _sync_space_binding(self) -> None:
        """推荐/关注的卡片可以展开；热榜没有正文，space 隐藏。"""
        visible = self.mode in ("feed", "follow")
        # 替换列表但保留键的位置，底栏顺序才不会乱；热榜里 show=False 直接隐藏
        self._bindings.key_to_bindings["space"] = [
            Binding("space", "toggle", "展开", show=visible)
        ]
        self.refresh_bindings()

    def _show_mode(self, mode: str) -> None:
        rows = self.rows_of(mode)
        view = self.view(mode)
        # 隐藏期间加载的新数据不会更新列表控件（比如首屏第二页推荐在切到热榜后到达）：
        # 切回来时 children 数量对不上就重排，别让列表停留在旧的一页上
        if self._built_width.get(mode) != self.list_width(mode) or len(view.children) != len(rows):
            # 宽度变了、或隐藏期间又加载了新数据（children 数量对不上）才重排
            self.fill_rows(mode, select=self.selection[mode])
        elif rows:
            # 宽度没变：直接复用已有列表，切标签不该再刷一遍
            index = min(max(0, self.selection[mode]), len(rows) - 1)
            self._apply_highlight(mode, index)
            self.selection[mode] = index
            if mode == self.mode:
                self.update_preview(index)
        self.refresh_status()
        self._sync_space_binding()
        view.focus()
        view.refresh(layout=True)

    def action_open_browser(self) -> None:
        """o：用浏览器打开当前条目。"""
        lv = self.view()
        index = lv.index or 0
        if not (0 <= index < len(self.rows)):
            return
        url = self.rows[index].url or ""
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        if url:
            self.app.open_url(url)

    def action_open_image(self) -> None:
        """打开原图：优先本地缓存（不重新下载，离线也能看）。"""
        lv = self.view()
        index = lv.index or 0
        if not (0 <= index < len(self.rows)) or not self.rows[index].image_url:
            self.set_status("这条没有配图")
            return
        url = self.rows[index].image_url
        cached = images.cache_path(url)
        self.app.open_url(cached.as_uri() if cached.exists() else url)

    # ---- worker 线程回主线程 ----



def _image_class(protocol):
    """按协议拿 Widget 类；没装 textual-image 或协议不支持时返回 None。"""
    if protocol is None:
        return None
    try:
        return inline.widget_class(protocol)
    except Exception:
        return None


def _escape_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
