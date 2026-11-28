"""知乎富文本 HTML → Rich Text。

块级元素之间留空行；公式用「…」包起来；图片输出 [图片 N] 占位；
外链还原成真实地址（含协议相对地址）。换行交给调用方。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

from rich.cells import cell_len
from rich.style import Style
from rich.text import Span, Text

BLOCK = {"p", "div", "section", "h1", "h2", "h3", "h4", "h5", "h6", "figure", "ul", "ol", "table", "pre"}
HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}
INLINE = {
    "b": Style(bold=True),
    "strong": Style(bold=True),
    "i": Style(italic=True),
    "em": Style(italic=True),
    "u": Style(underline=True),
    "s": Style(strike=True),
    "del": Style(strike=True),
    "code": Style(bold=True),
}
SKIP = {"script", "style", "noscript"}

# 锚文本本身就是 URL 时，超过这个显示宽度才截断，否则原样保留
LINK_TEXT_MAX = 30


# 付费内容（盐选）的收尾提示原本是写给手机 App 的，桌面端用浏览器看，文案跟着改
PAYWALL_REWRITES = (
    ("使用 App 查看完整内容", "使用浏览器查看完整内容"),
    ("仅支持在 App 中查看", "仅支持在浏览器中查看"),
    ("App 内查看", "浏览器内查看"),
)


# 终端渲染 emoji 的宽度经常和 Rich 的计算不一致（宽了会压住后面的字），
# 正文里一律去掉：emoji 区、杂项符号、装饰符号、变体选择符、ZWJ、键帽。
_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
    (0xFE00, 0xFE0F),
    (0x200D, 0x200D),
    (0x20E3, 0x20E3),
)


def strip_emoji(text: str) -> str:
    """去掉宽度不可靠的 emoji / 变体选择符，避免和后面的文字重叠。"""
    return "".join(
        ch for ch in text if not any(lo <= ord(ch) <= hi for lo, hi in _EMOJI_RANGES)
    )


def _looks_like_url(text: str) -> bool:
    low = text.lstrip("\u200b\ufeff\u200e\u200f").lower()
    return low.startswith(("http://", "https://", "www."))


def shorten_url_text(url: str, limit: int = LINK_TEXT_MAX) -> str:
    """长 URL 缩短成「域名 + 首段路径」。

    https://xg.zhihu.com/plugin/6660…?BIZ=ECOMMERCE  →  https://xg.zhihu.com/plugin…
    """
    parsed = urlparse(url)
    if not parsed.netloc:
        return f"{url[: limit - 1]}…"
    head = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme else parsed.netloc
    segments = [part for part in parsed.path.split("/") if part]
    if segments:
        head += "/" + segments[0]
    if cell_len(head) > limit:
        head = head[: limit - 1]
    return f"{head}…"


def real_url(href: str) -> str:
    """把知乎正文里的各种 href 还原成能直接打开的绝对地址。

    见过的形态：
    - `https://link.zhihu.com/?target=<urlencoded>` —— 外链都走这个跳转
    - `//www.zhihu.com/people/...`、`//www.zhihu.com/question/.../answer/...`
      —— 协议相对地址（@某人、站内链接），直接丢给浏览器打不开
    - `/question/123` —— 站内相对路径
    """
    href = (href or "").strip()
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc == "link.zhihu.com":
        target = parse_qs(parsed.query).get("target")
        if target:
            href = unquote(target[0])
            parsed = urlparse(href)
    if href.startswith("//"):
        return f"https:{href}"
    # 付费内容的「查看」按钮指向 oia.zhihu.com 的 App 落地页，换成正常回答页
    parsed = urlparse(href)
    if parsed.netloc == "oia.zhihu.com":
        match = re.fullmatch(r"/answer/(\d+)/?", parsed.path)
        if match:
            return f"https://www.zhihu.com/answer/{match.group(1)}"
    if parsed.netloc == "www.zhihu.com":
        match = re.fullmatch(r"/appview/answer/(\d+)/?", parsed.path)
        if match:
            return f"https://www.zhihu.com/answer/{match.group(1)}"
        match = re.fullmatch(r"/appview/p/(\d+)/?", parsed.path)
        if match:
            return f"https://zhuanlan.zhihu.com/p/{match.group(1)}"
    if href.startswith("/"):
        return f"https://www.zhihu.com{href}"
    return href


def link_style(url: str) -> Style:
    """链接样式：不加下划线（网页端也只有颜色区分），但保留可点击。"""
    return Style(link=url, meta={"@click": f"app.open_url({url!r})"})


def _without_bold(style: Style) -> Style:
    """去掉加粗，保留颜色/斜体/下划线/链接等其它装饰。"""
    if not style.bold:
        return style
    return Style(
        color=style.color,
        bgcolor=style.bgcolor,
        dim=style.dim,
        italic=style.italic,
        underline=style.underline,
        blink=style.blink,
        reverse=style.reverse,
        conceal=style.conceal,
        strike=style.strike,
        underline2=style.underline2,
        frame=style.frame,
        encircle=style.encircle,
        overline=style.overline,
        link=style.link,
        meta=style.meta,
    )


class _Renderer(HTMLParser):
    def __init__(self, *, emphasize: bool = True, compact: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.text = Text()
        self.stack: list[tuple[str, Style]] = []
        self.skip_depth = 0
        self.quote_depth = 0
        self.pre_depth = 0
        self.math_stack: list[bool] = []
        self.video_stack: list[bool] = []
        self.link_stack: list[tuple[int, str]] = []   # (锚文本起点, href)
        self.emphasize = emphasize
        self.compact = compact
        self.image_index = 0

    # ---- 基础操作 ----

    def _style(self) -> Style | None:
        return Style.combine([s for _, s in self.stack]) if self.stack else None

    def _trailing_newlines(self) -> int:
        plain = self.text.plain
        return len(plain) - len(plain.rstrip("\n"))

    def _newline(self, count: int) -> None:
        if not self.text.plain:
            return
        self.text.rstrip()
        missing = count - self._trailing_newlines()
        if missing > 0:
            self.text.append("\n" * missing)
            if self.quote_depth:
                self.text.append("▎ ", style="dim")

    def _write(self, data: str, style: Style | None = None) -> None:
        data = strip_emoji(data)
        if not data:
            return
        self.text.append(data, style=style if style is not None else self._style())

    def _push(self, tag: str, style: Style) -> None:
        self.stack.append((tag, style))

    def _pop(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i]
                return

    # ---- 解析 ----

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""

        if tag in SKIP:
            self.skip_depth += 1
            return

        if tag == "span":
            is_math = bool(a.get("data-tex"))
            self.math_stack.append(is_math)
            if is_math and not self.skip_depth:
                self._write(f"「{a['data-tex']}」", Style(italic=True))
            if is_math:
                self.skip_depth += 1
            return

        if tag == "a" and ("video-box" in cls or "data-video-id" in a):
            if not self.skip_depth:
                self._newline(2)
                href = real_url(a.get("href") or "")
                style = link_style(href) if href else Style(dim=True)
                self._write("▶ [视频]", style + Style(dim=True) if href else style)
                self._newline(2)
            self.skip_depth += 1
            self.video_stack.append(True)
            return

        if tag == "a":
            self.video_stack.append(False)
            self.link_stack.append((len(self.text), real_url(a.get("href") or "")))
            if self.skip_depth:
                return
            if a.get("href"):
                self._push(tag, link_style(real_url(a["href"])))
            return

        if self.skip_depth:
            return

        if tag in HEADING:
            self._newline(2)
            self._push(tag, Style(bold=True) if self.emphasize else Style())
        elif tag in BLOCK:
            if not (self.compact and tag in ("p", "div", "section")):
                self._newline(2)
        elif tag == "br":
            self._write("\n")
            if self.quote_depth:
                self._write("▎ ", Style(dim=True))
        elif tag == "li":
            self._newline(1)
            self._write("• ")
        elif tag == "blockquote":
            self._newline(2)
            self.quote_depth += 1
            self._write("▎ ", Style(dim=True))
            self._push(tag, Style(dim=True))
        elif tag == "hr":
            self._newline(2)
            self._write("─" * 24, Style(dim=True))
            self._newline(2)
        elif tag == "figcaption":
            self._newline(1)
            self._push(tag, Style(dim=True))
        elif tag == "pre":
            self._newline(2)
            self.pre_depth += 1
            self._push(tag, Style(dim=True))
        elif tag == "tr":
            self._newline(1)
        elif tag in ("td", "th"):
            if self.text.plain and not self.text.plain.endswith("\n"):
                self._write(" │ ", Style(dim=True))
        elif tag == "img":
            self._image(a)
        elif tag in INLINE:
            style = INLINE[tag]
            if not self.emphasize:
                # code 用 dim 保留一点区分，其余去掉加粗
                style = Style(dim=True) if tag == "code" else _without_bold(style)
            self._push(tag, style)

    def _image(self, attrs: dict) -> None:
        tex = attrs.get("alt") if attrs.get("eeimg") else None
        if tex:
            self._write(f"「{tex}」", Style(italic=True))
            return
        src = attrs.get("data-original") or attrs.get("data-actualsrc") or attrs.get("src") or ""
        self.image_index += 1
        self._newline(1)
        label = f"[图片 {self.image_index}]"
        # 图片只留一个 [图片 N]，本身就是链接（带下划线），不再额外写「链接」
        if src.startswith("http"):
            self._write(label, link_style(src) + Style(underline=True, dim=True))
        else:
            self._write(label, Style(dim=True))
        self._newline(1)

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if tag == "span":
            if self.math_stack and self.math_stack.pop():
                self.skip_depth = max(0, self.skip_depth - 1)
            return
        if tag == "a":
            if self.link_stack:
                start, url = self.link_stack.pop()
                self._shorten_anchor(start, url)
            if self.video_stack and self.video_stack.pop():
                self.skip_depth = max(0, self.skip_depth - 1)
                return
            # 链接样式只作用于锚内部，否则后面的正文会一路带着链接/下划线
            self._pop(tag)
        if self.skip_depth:
            return

        if tag in HEADING:
            self._pop(tag)
            self._newline(2)
        elif tag in BLOCK or tag == "li":
            if self.compact and tag in ("p", "div", "section"):
                if self.text.plain and not self.text.plain.endswith(("\n", " ")):
                    self._write(" ")
            else:
                self._newline(2 if tag in BLOCK else 1)
        elif tag == "blockquote":
            self._pop(tag)
            self.quote_depth = max(0, self.quote_depth - 1)
            self._newline(2)
        elif tag == "figcaption":
            self._pop(tag)
            self._newline(2)
        elif tag == "pre":
            self._pop(tag)
            self.pre_depth = max(0, self.pre_depth - 1)
            self._newline(2)
        elif tag in INLINE:
            self._pop(tag)

    def _shorten_anchor(self, start: int, url: str) -> None:
        """锚文本是 URL 且太长时，把这段文字换成「域名 + 首段路径」，链接不变。

        知乎的链接卡片会把 URL 拆成多个 span（https://、xg.zhihu.com/plugin/634、
        5f7f…?BIZ=…），所以只能在 </a> 时按整段判断。
        """
        plain = self.text.plain
        if start >= len(plain):
            return
        raw = plain[start:].strip()
        body = raw.lstrip("\u200b\ufeff\u200e\u200f")
        if not body or not _looks_like_url(body) or cell_len(body) <= LINK_TEXT_MAX:
            return
        short = shorten_url_text(body)
        kept = [span for span in self.text.spans if span.end <= start]
        text = Text(plain[:start] + short)
        text.spans.extend(kept)
        text.spans.append(
            Span(start, start + len(short), link_style(url) if url else Style(dim=True))
        )
        self.text = text

    def handle_data(self, data):
        if self.skip_depth:
            return
        if not self.pre_depth:
            data = re.sub(r"\s+", " ", data)
            for old_text, new_text in PAYWALL_REWRITES:
                if old_text in data:
                    data = data.replace(old_text, new_text)
            if not self.text.plain or self.text.plain.endswith("\n"):
                data = data.lstrip()
        self._write(data)


def render(html: str, *, emphasize: bool = True, compact: bool = False) -> Text:
    """把知乎富文本 HTML 转成 Text。

    `emphasize=False` 时不再给 b/strong/code/标题加粗：列表卡片里正文要和折叠态
    保持一致的字重，避免一按空格就整段变粗。
    """
    parser = _Renderer(emphasize=emphasize, compact=compact)
    parser.feed(html or "")
    parser.close()
    text = parser.text
    text.rstrip()
    return text


def plain(html: str) -> str:
    return render(html).plain
