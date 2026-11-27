"""主屏：左侧列表 + 右侧预览。

B2 先接热榜；推荐流在同一个列表壳子里继续加。
"""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_hot
from ..api.models import HotItem, format_count
from ..render import images, inline
from .reader import ReaderScreen
from .textfit import split_two_lines

THUMB_WIDTH = 32      # 缩略图最大列数
THUMB_MAX_ROWS = 9    # 缩略图最大行数


class HomeScreen(Screen):
    BINDINGS = [
        ("q", "app.quit", "退出"),
        ("question_mark", "app.help", "帮助"),
        ("1", "tab_hot", "热榜"),
        ("2", "tab_feed", "推荐"),
        ("r", "reload", "刷新"),
        ("enter", "open", "打开"),
        ("s", "app.settings", "设置"),
        ("l", "app.login", "登录"),
        ("m", "app.boss", "老板键"),
        ("o", "open_image", "图片"),
        Binding("j", "down", "下移", show=False),
        Binding("k", "up", "上移", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.items: list[HotItem] = []
        self.mode = "hot"
        self.busy = False
        self._preview_seq = 0
        self._image_timer = None
        self._mouse_ready = False
        self._protocol = inline.detect()
        self._image_cls = _image_class(self._protocol)

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(Text("知乎 · 摸鱼", style="bold"), id="brand")
            yield Static("未登录", id="who")
        yield Static(id="tabs")
        with Horizontal(id="main"):
            yield ListView(id="list")
            with Vertical(id="preview"):
                with VerticalScroll(id="preview-scroll"):
                    yield Static(id="preview-body")
                if self._image_cls is not None:
                    yield self._image_cls(id="preview-image")
                    yield Static("▸ 点击查看原图", id="image-hint")
        yield Static(id="statusbar")
        yield Footer()

    def on_mount(self) -> None:
        self.show_identity()
        self.render_tabs()
        # 启动瞬间终端可能送来一个合成的鼠标位置事件，等一下再接管
        self.set_timer(0.5, lambda: setattr(self, "_mouse_ready", True))
        self.load_hot()

    # ---- 顶栏 / 标签 ----

    def show_identity(self) -> None:
        session = self.app.session
        who = self.query_one("#who", Static)
        who.update(Text(f"● {session.name}", style="dim") if session else Text("未登录", style="dim"))

    def render_tabs(self) -> None:
        tabs = Text()
        hot_style = "reverse bold" if self.mode == "hot" else "dim"
        feed_style = "reverse bold" if self.mode == "feed" else "dim"
        tabs.append(" 1 热榜 ", style=hot_style)
        tabs.append("   ")
        tabs.append(" 2 推荐 ", style=feed_style)
        self.query_one("#tabs", Static).update(tabs)

    def set_status(self, message: str, *, error: bool = False) -> None:
        style = "bold red" if error else "dim"
        self.query_one("#statusbar", Static).update(Text(message, style=style))

    # ---- 数据 ----

    @work(thread=True, exclusive=True, group="hot")
    def load_hot(self) -> None:
        self.busy = True
        self._post(self.set_status, "热榜加载中…")
        self._post(self.show_message, Text("加载中…", style="dim"))
        try:
            items = fetch_hot(self.app.api, limit=50)
        except AuthError:
            self._post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self._post(self.fail, f"触发了知乎风控：{exc}", "稍后再试，或按 l 重新登录")
            return
        except ApiError as exc:
            self._post(self.fail, f"加载失败：{exc}", "按 r 重试")
            return
        self._post(self.show_hot, items)

    def show_hot(self, items: list[HotItem]) -> None:
        self.busy = False
        self.items = items
        if not items:
            self.query_one("#list", ListView).clear()
            self.show_message(Text("热榜是空的，按 r 重试", style="dim"))
            self.set_status("热榜为空")
            return
        self.fill_rows(select=0)
        stamp = datetime.now().strftime("%H:%M")
        self.set_status(f"热榜 {len(items)} 条 · 更新于 {stamp}")

    def fill_rows(self, select: int | None = None) -> None:
        """按当前列表宽度重排每一行（窗口变窄/变宽时会重排）。"""
        lv = self.query_one("#list", ListView)
        keep = select if select is not None else (lv.index or 0)
        width = max(16, lv.size.width - 2)
        lv.clear()
        for index, item in enumerate(self.items, 1):
            lv.append(ListItem(Label(self._row_text(index, item, width))))
        if self.items:
            lv.index = min(keep, len(self.items) - 1)
            self.update_preview(lv.index or 0)

    def _row_text(self, index: int, item: HotItem, width: int) -> Text:
        """序号 + 标题（最多两行）+ 热度（单独一行）。

        每条固定 2~3 行：标题一行时共 2 行；标题两行时共 3 行。
        中文按 2 格计算，过长用省略号，不会切在半个字上。
        """
        prefix = f"{index:>2} "
        indent = " " * cell_len(prefix)
        inner = width - cell_len(prefix)
        first, second = split_two_lines(item.title, inner)

        text = Text()
        text.append(prefix, style="dim")
        text.append(first)

        if second:
            text.append("\n")
            text.append(indent, style="dim")
            text.append(second)

        if item.heat:
            text.append("\n")
            text.append(indent, style="dim")
            text.append(item.heat, style="dim")
        return text

    def on_resize(self, event) -> None:
        if self.items:
            self.fill_rows()

    # ---- 预览 ----

    def update_preview(self, index: int) -> None:
        if not (0 <= index < len(self.items)):
            return
        item = self.items[index]
        self._preview_seq += 1
        seq = self._preview_seq
        self.hide_image()

        body = Text()
        body.append(item.title + "\n\n", style="bold")

        meta = []
        if item.heat:
            meta.append(item.heat)
        if item.answers:
            meta.append(f"{format_count(item.answers)} 回答")
        if item.followers:
            meta.append(f"{format_count(item.followers)} 关注")
        if meta:
            body.append(" · ".join(meta) + "\n\n", style="dim")

        excerpt = " ".join(item.excerpt.split())  # 摘要里可能带换行，先压平
        if excerpt:
            if len(excerpt) > 90:
                excerpt = excerpt[:90].rstrip() + "…"
            body.append(excerpt + "\n\n", style="dim")

        if item.image_url:
            if self._image_cls is None:
                body.append(
                    f"[图片] {inline.describe(self._protocol)}，按 o 打开\n\n",
                    style="dim",
                )
            elif self.app.config.image_mode != "thumb":
                body.append("[图片] 已在设置里关闭，按 o 打开\n\n", style="dim")

        body.append("Enter 查看回答\n", style="dim")
        url = f"zhihu.com/question/{item.qid}"
        budget = max(12, self.query_one("#preview").size.width - 3)
        if cell_len(url) > budget:
            cut = Text(url)
            cut.truncate(budget, overflow="ellipsis")
            url = cut.plain
        body.append(url, style="dim italic")

        self.query_one("#preview-body", Static).update(body)

        if item.image_url and self._image_cls is not None and self.app.config.image_mode == "thumb":
            if self._image_timer is not None:
                self._image_timer.stop()
            # 选中 0.25 秒后还没换走，才去下载并画图
            self._image_timer = self.set_timer(0.25, lambda: self.load_image(item.image_url, seq))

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
        self._post(self.apply_image, image, seq)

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

    def fail(self, message: str, hint: str) -> None:
        self.busy = False
        self.set_status(message, error=True)
        self.show_message(Text(f"{message}\n\n{hint}", style="dim"))

    # ---- 鼠标：悬浮预览 + 点击看图 ----

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._mouse_ready:
            return
        if self._over_image(event.widget):
            self.set_status("点击图片可在浏览器打开原图")
            return

        index = self._list_item_index(event.widget)
        if index is None:
            return
        # 悬停即选中：高亮和右侧预览始终一致，避免"预览是这条、高亮是那条"
        view = self.query_one("#list", ListView)
        if view.index != index:
            view.index = index

    def on_click(self, event: events.Click) -> None:
        if self._over_image(event.widget):
            self.action_open_image()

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
            return list(self.query_one("#list", ListView).children).index(node)
        except ValueError:
            return None

    # ---- 交互 ----

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view.index is not None:
            self.update_preview(event.list_view.index)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self.action_open()

    def action_open(self) -> None:
        index = self.query_one("#list", ListView).index or 0
        if 0 <= index < len(self.items):
            item = self.items[index]
            self.app.push_screen(ReaderScreen(item.qid, item.title))

    def action_reload(self) -> None:
        if self.mode == "hot":
            self.load_hot()
        else:
            self.set_status("推荐流在下一步接入")

    def action_tab_hot(self) -> None:
        self.mode = "hot"
        self.render_tabs()
        if self.items:
            self.query_one("#list", ListView).focus()
        else:
            self.load_hot()

    def action_tab_feed(self) -> None:
        self.set_status("推荐流在下一步接入")

    def action_open_image(self) -> None:
        """打开原图：优先本地缓存（不重新下载，离线也能看）。"""
        lv = self.query_one("#list", ListView)
        index = lv.index or 0
        if not (0 <= index < len(self.items)) or not self.items[index].image_url:
            self.set_status("这条没有配图")
            return
        url = self.items[index].image_url
        cached = images.cache_path(url)
        self.app.open_url(cached.as_uri() if cached.exists() else url)

    def action_down(self) -> None:
        self.query_one("#list", ListView).action_cursor_down()

    def action_up(self) -> None:
        self.query_one("#list", ListView).action_cursor_up()

    # ---- worker 线程回主线程 ----

    def _post(self, fn, *args) -> None:
        if not self.is_mounted:
            return
        try:
            self.app.call_from_thread(fn, *args)
        except RuntimeError:
            pass


def _image_class(protocol):
    """按协议拿 Widget 类；没装 textual-image 或协议不支持时返回 None。"""
    if protocol is None:
        return None
    try:
        return inline.widget_class(protocol)
    except Exception:
        return None
