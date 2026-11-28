"""阅读页：上方问题区（标题 + 描述），下方回答列表，默认收起、空格展开。"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Label, ListItem, ListView, Static

from ..api.client import ApiError, AuthError, RiskBlocked
from ..api.endpoints import fetch_answer, fetch_answers
from ..api.models import Answer, Question
from ..render import html as html_render
from . import palette
from .avatar import avatar
from .shortcuts import ShortcutBar
from .common import PageMixin, excerpt, fmt_date
from .comments import CommentsScreen
from .textfit import clip_display_lines, split_two_lines

QUESTION_MAX_LINES = 2   # 问题描述最多显示几行（问题区要小）
ANSWER_BODY_LINES = 3    # 收起时正文最多显示几行（作者行另算）
PAGE_SIZE = 10


class ReaderScreen(PageMixin, Screen):
    BINDINGS = [
        ("escape", "app.pop_screen", "返回"),
        ("space", "toggle", "展开/收起"),
        ("o", "open_browser", "浏览器打开"),
        ("r", "reload", "刷新"),
        Binding("R", "reload", show=False),
        ("c", "comments", "评论"),
        ("t", "toggle_sort", "切换排序"),
    ]

    def __init__(self, qid: str, title: str = "", focus: Answer | None = None) -> None:
        super().__init__()
        self.qid = qid
        self.title_hint = title
        self.question = Question(qid=qid, title=title)
        self.focus = focus  # 从推荐点进来的那条回答，会被置顶显示
        self.answers: list[Answer] = []
        self.expanded: set[str] = set()
        self.has_more = True
        self.sort_by = "default"   # default=网页默认排序，created=按时间
        self._focus_saved = focus
        self.busy = False

    # ---- 布局 ----

    def compose(self) -> ComposeResult:
        with Vertical(id="reader"):
            yield Static(id="question-panel")
            yield ListView(id="answers")
        yield Static("", classes="gap")
        yield Static(id="statusbar")
        yield ShortcutBar()

    def on_mount(self) -> None:
        # 不预填：从推荐点进来时也等回答列表拉完再一次性渲染，
        # 避免"先画置顶那条、接口回来又刷一遍"的闪动
        self.set_status("加载中…")
        self.load_answers(0)

    # ---- 数据 ----

    @work(thread=True, group="answers")
    def load_answers(self, offset: int) -> None:
        self.busy = True
        if offset == 0:
            self.post(self.set_status, "加载中…")
            self._fill_focus_content()
        try:
            question, answers, has_more = fetch_answers(
                self.app.api, self.qid, offset=offset, limit=PAGE_SIZE, sort_by=self.sort_by
            )
        except AuthError:
            self.post(self.app.require_login)
            return
        except RiskBlocked as exc:
            self.post(self.fail, f"触发了知乎风控：{exc}")
            return
        except ApiError as exc:
            self.post(self.fail, f"加载失败：{exc}")
            return
        self.post(self.apply, question, answers, has_more, offset)

    def _fill_focus_content(self) -> None:
        """推荐流经常只给摘要，置顶那条的正文要单独补一次（worker 线程调用）。"""
        focus = self.focus
        if focus is None or focus.content_html:
            return
        try:
            full = fetch_answer(self.app.api, focus.aid)
        except (AuthError, RiskBlocked, ApiError):
            return
        if full and full.content_html:
            self.post(self.replace_focus, full)

    def replace_focus(self, full: Answer) -> None:
        """补到正文后替换置顶那条（保持它仍是第一条）。"""
        if self.focus is None or full.aid != self.focus.aid:
            return
        self.focus = full
        if not self.answers or self.answers[0].aid != full.aid:
            return
        self.answers[0] = full
        self.expanded.add(full.aid)
        self.update_answer_row(0)

    def apply(
        self,
        question: Question,
        answers: list[Answer],
        has_more: bool,
        offset: int,
    ) -> None:
        self.busy = False
        had_total = self.question.answer_count
        if question.title:
            self.question = question
        elif not self.question.title:
            self.question.title = self.title_hint or "(无标题)"
        self.has_more = has_more

        if offset == 0:
            # 置顶那条也在这份默认列表里，按 aid 去重（官网就是这么做的）
            rest = [a for a in answers if not self.focus or a.aid != self.focus.aid]
            self.answers = ([self.focus] if self.focus else []) + rest
            self.render_question()
            self.fill_answers(select=0)
        else:
            # 续页只往后追加，不重建列表：选中项和滚动位置都不会动
            known = {a.aid for a in self.answers}
            added = [a for a in answers if a.aid not in known]
            start = len(self.answers)
            self.answers.extend(added)
            if self.question.answer_count and not had_total:
                self.render_question()  # 总数这次才拿到，补一次问题区
            self.append_answers(added, start)

        if not self.answers:
            self.set_status("这个问题还没有回答")

    # ---- 问题区 ----

    def render_question(self) -> None:
        q = self.question
        width = max(20, self.size.width - 5)

        text = Text()
        heading = f"bold {palette.title(self.app)}"
        body = palette.body(self.app)
        first, second = split_two_lines(q.title or "(无标题)", width)
        text.append(first, style=heading)
        if second:
            text.append("\n" + second, style=heading)

        # 回答数不放这里（底部状态栏已经有「已加载 / 总数」），只留关注数
        if q.follower_count:
            text.append(f"\n{q.follower_count} 关注", style=body)

        if q.detail_html:
            detail = html_render.render(q.detail_html, emphasize=False)
            detail = clip_display_lines(detail, QUESTION_MAX_LINES, width)
            if detail.plain.strip():
                text.append("\n")
                start = len(text)
                text.append_text(detail)
                text.stylize(body, start, len(text))

        self.query_one("#question-panel", Static).update(text)

    # ---- 回答列表 ----

    def fill_answers(self, select: int | None = None) -> None:
        view = self.query_one("#answers", ListView)
        keep = select if select is not None else (view.index or 0)
        width = max(20, self.size.width - 5)
        view.clear()
        for index, answer in enumerate(self.answers):
            view.append(ListItem(Label(self._answer_text(index, answer, width))))
        if self.answers:
            target = min(keep, len(self.answers) - 1)
            self._select(target)
            # append 是异步挂载的，等一帧再补一次，否则高亮可能挂到空列表上
            self.set_timer(0.01, lambda: self._select_settled(target))
        self.update_status()

    def _select_settled(self, target: int) -> None:
        """补挂高亮用：期间用户已经移动过选中项就不要覆盖。"""
        view = self.query_one("#answers", ListView)
        if view.index is not None and view.index != target:
            return
        self._select(target)

    def _select(self, index: int) -> None:
        """把选中项钉在 index 上（走 ListItem.highlighted 反应式，别直接改 class）。"""
        view = self.query_one("#answers", ListView)
        if not self.is_mounted or not view.children:
            return
        index = min(max(0, index), len(view.children) - 1)
        if view.index != index:
            view.index = index
        for position, child in enumerate(view.children):
            child.highlighted = position == index

    def append_answers(self, added: list[Answer], start: int) -> None:
        """把新一页追加到末尾，保持当前选中项与滚动位置。"""
        view = self.query_one("#answers", ListView)
        width = max(20, self.size.width - 5)
        for offset, answer in enumerate(added):
            view.append(ListItem(Label(self._answer_text(start + offset, answer, width))))
        self.update_status()

    def _answer_text(self, index: int, answer: Answer, width: int) -> Text:
        expanded = answer.aid in self.expanded
        name, muted = palette.name(self.app), palette.body(self.app)
        text = Text()
        # 行首就是序号，紧跟正文：去掉三角后不留对齐留白
        text.append(f"{index + 1} ", style=muted)
        text.append_text(avatar(answer.author.name))
        text.append(answer.author.name, style=f"bold {name}")
        # 固定顺序：赞同 / 收藏 / 评论 / 时间，0 也显示
        meta = [
            f"▲{answer.votes}",
            f"收藏{answer.favlists}",
            f"评论{answer.comments}",
        ]
        when = fmt_date(answer.created)
        if when:
            meta.append(when)
        if meta:
            text.append("  " + "  ".join(meta), style=muted)
        if answer.content_html:
            text.append("  " + ("▾" if expanded else "▸"), style=muted)
        # 作者与正文之间不留空行（间距减半）
        text.append("\n")

        if answer.collapsed:
            reason = f"（{answer.collapse_reason}）" if answer.collapse_reason else ""
            body = Text(f"该回答已被知乎折叠{reason}，可到浏览器查看")
            start = len(text)
            text.append_text(body)
            text.stylize(muted, start, len(text))
            return text

        if expanded:
            start = len(text)
            text.append_text(html_render.render(answer.content_html, emphasize=False))
            text.stylize(muted, start, len(text))
        else:
            # 收起态正文最多 ANSWER_BODY_LINES 行，按显示宽度裁（超了补省略号）
            preview = excerpt(answer.content_html, limit=width * ANSWER_BODY_LINES * 2)
            body = Text(preview or "(空)")
            body = clip_display_lines(body, ANSWER_BODY_LINES, width)
            start = len(text)
            text.append_text(body)
            text.stylize(muted, start, len(text))
        # 条目之间的空行交给 CSS 的 margin（在边框外面），选中竖线只包住内容
        return text

    def hidden_count(self) -> int:
        """已经拉到底、但接口总数比实际拿到的多：差额就是被折叠/隐藏的回答。"""
        total = self.question.answer_count
        if self.has_more or not total:
            return 0
        return max(0, total - len(self.answers))

    def update_status(self) -> None:
        loaded = len(self.answers)
        total = self.question.answer_count or loaded
        view = self.query_one("#answers", ListView)
        position = (view.index or 0) + 1 if loaded else 0
        folded = sum(1 for answer in self.answers if answer.collapsed) + self.hidden_count()
        tail = f"  已折叠 {folded}" if folded else ""
        mode = "按时间" if self.sort_by == "created" else "默认"
        self.set_status(f"{position} / {total} 个回答{tail}  回答排序：{mode}")


    def fail(self, message: str) -> None:
        self.busy = False
        self.set_status(message, error=True)
        if not self.answers:
            # 加载失败时至少把问题标题显示出来，别整页空白
            self.render_question()

    # ---- 交互 ----

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        self.update_status()
        index = event.list_view.index
        if index is None:
            return
        # 选中到已加载的最后一条时预取下一页。busy 必须在这里同步置位——
        # worker 里再置位有延迟，连按 j 会重复发同一个请求
        if index >= len(self.answers) - 1 and self.has_more and not self.busy:
            self.busy = True
            self.load_answers(len(self.answers))

    def action_toggle_sort(self) -> None:
        """t：默认排序 ↔ 按时间。切换后清空列表、回到第一条。"""
        self.sort_by = "created" if self.sort_by == "default" else "default"
        self.answers = []
        self.expanded.clear()
        # 「按时间」不再把推荐回答置顶；切回默认时恢复
        self.focus = self._focus_saved if self.sort_by == "default" else None
        self.has_more = True
        self.set_status("加载中…")
        self.load_answers(0)

    def action_toggle(self) -> None:
        view = self.query_one("#answers", ListView)
        index = view.index
        if index is None or not (0 <= index < len(self.answers)):
            return
        answer = self.answers[index]
        if answer.aid in self.expanded:
            self.expanded.discard(answer.aid)
        else:
            self.expanded.add(answer.aid)
        # 只重绘这一条，避免整表重建（也保住选中态的高亮/竖线）
        self.update_answer_row(index)
        # 展开后把它滚到视口顶部，正文第一行不用再找
        if answer.aid in self.expanded:
            # 等布局把新行高算进去再滚，否则滚的是旧位置
            self.set_timer(0.05, lambda: self._scroll_item_to_top(index))

    def update_answer_row(self, index: int) -> None:
        view = self.query_one("#answers", ListView)
        if not (0 <= index < len(view.children)):
            return
        width = max(20, self.size.width - 5)
        item = view.children[index]
        item.query_one("Label").update(self._answer_text(index, self.answers[index], width))
        item.refresh(layout=True)
        self.update_status()

    def _scroll_item_to_top(self, index: int) -> None:
        view = self.query_one("#answers", ListView)
        if not (0 <= index < len(view.children)):
            return
        item = view.children[index]
        target = view.scroll_y + (item.region.y - view.region.y)
        view.scroll_to(y=max(0, target), animate=False)

    def action_reload(self) -> None:
        self.expanded.clear()
        self.has_more = True
        self.busy = True
        self.load_answers(0)

    def action_open_browser(self) -> None:
        view = self.query_one("#answers", ListView)
        index = view.index or 0
        if 0 <= index < len(self.answers):
            self.app.open_url(f"https://www.zhihu.com/question/{self.qid}/answer/{self.answers[index].aid}")
        else:
            self.app.open_url(f"https://www.zhihu.com/question/{self.qid}")

    def action_comments(self) -> None:
        view = self.query_one("#answers", ListView)
        index = view.index or 0
        if not (0 <= index < len(self.answers)):
            self.set_status("还没有回答")
            return
        answer = self.answers[index]
        self.app.push_screen(
            CommentsScreen(
                answer.aid,
                self.question.title,
                answer.author.name,
                excerpt(answer.content_html),
            )
        )

    # ---- worker 线程回主线程 ----
