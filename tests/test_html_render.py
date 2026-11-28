"""知乎 HTML → 终端富文本。"""

from __future__ import annotations

from zhtui.render import html as h


def test_paragraphs_separated_by_blank_line() -> None:
    text = h.render("<p>第一段</p><p>第二段</p>").plain
    assert "第一段\n\n第二段" in text


def test_headings_are_bold() -> None:
    art = h.render("<h2>小标题</h2><p>正文</p>")
    assert "小标题" in art.plain
    styles = [str(span.style) for span in art.spans]
    assert any("bold" in s for s in styles)


def test_list_items_become_bullets() -> None:
    text = h.render("<ul><li>甲</li><li>乙</li></ul>").plain
    assert "• 甲" in text
    assert "• 乙" in text


def test_blockquote_is_marked() -> None:
    text = h.render("<blockquote><p>引用内容</p></blockquote>").plain
    assert "▎" in text
    assert "引用内容" in text


def test_math_tex_wrapped() -> None:
    text = h.render('<p>公式 <span data-tex="x^2">x^2</span> 结束</p>').plain
    assert "「x^2」" in text


def test_external_link_unwrapped() -> None:
    art = h.render('<p><a href="https://link.zhihu.com/?target=https%3A//example.com/a">点我</a></p>')
    assert "点我" in art.plain
    links = [span.style.link for span in art.spans if span.style and span.style.link]
    assert "https://example.com/a" in links


def test_image_becomes_placeholder() -> None:
    art = h.render('<figure><img src="https://pic1.zhimg.com/x.jpg"></figure>')
    text = art.plain
    assert "[图片 1]" in text
    # 图片只占一个占位符，不再跟一个「链接」后缀
    assert "链接" not in text
    # 占位符本身就是链接（下划线），点它打开原图
    spans = [(span.start, span.end, span.style) for span in art.spans if span.style]
    label = [
        style
        for start, end, style in spans
        if text[start:end] == "[图片 1]"
    ]
    assert label, "占位符应该带链接样式"
    assert label[0].link == "https://pic1.zhimg.com/x.jpg"
    assert label[0].underline is True


def test_script_and_style_ignored() -> None:
    text = h.render("<style>.a{}</style><p>正文</p><script>1</script>").plain
    assert "正文" in text
    assert ".a" not in text


def test_plain_helper_strips_markup() -> None:
    assert h.plain("<p>你好<b>世界</b></p>").strip() == "你好世界"


def test_empty_html() -> None:
    assert h.render("").plain == ""
    assert h.render(None).plain == ""

# ---- 卡片模式：正文不加粗 ----


def test_emphasize_false_drops_all_bold() -> None:
    art = h.render("<p>普通<strong>粗</strong><code>code</code></p><h2>标题</h2>", emphasize=False)
    assert "粗" in art.plain and "code" in art.plain
    assert not [span for span in art.spans if "bold" in str(span.style)], "卡片正文不该有加粗"


def test_emphasize_true_keeps_bold() -> None:
    art = h.render("<p>普通<strong>粗</strong></p>")
    assert [span for span in art.spans if "bold" in str(span.style)]


# ---- 链接形态 ----


def test_real_url_unwraps_link_zhihu() -> None:
    assert (
        h.real_url("https://link.zhihu.com/?target=https%3A//example.com/a%3Fb%3D1")
        == "https://example.com/a?b=1"
    )


def test_real_url_fixes_protocol_relative() -> None:
    assert h.real_url("//www.zhihu.com/people/abc") == "https://www.zhihu.com/people/abc"
    assert (
        h.real_url("//www.zhihu.com/question/1/answer/2")
        == "https://www.zhihu.com/question/1/answer/2"
    )


def test_real_url_fixes_relative_path() -> None:
    assert h.real_url("/question/123") == "https://www.zhihu.com/question/123"


def test_real_url_keeps_absolute() -> None:
    assert h.real_url("https://example.com/x") == "https://example.com/x"
    assert h.real_url("") == ""


# ---- 链接文本太长时缩短 ----


def _link_of(rendered):
    return [str(span.style.link) for span in rendered.spans if span.style and span.style.link]


def test_long_url_text_is_shortened() -> None:
    src = (
        '<p><a href="https://xg.zhihu.com/plugin/6660512696698bbec162e7990f655c26?BIZ=ECOMMERCE">'
        "https://xg.zhihu.com/plugin/6660512696698bbec162e7990f655c26?BIZ=ECOMMERCE</a></p>"
    )
    rendered = h.render(src)
    assert rendered.plain == "https://xg.zhihu.com/plugin…"
    # 链接本身还是完整地址
    assert _link_of(rendered) == [
        "https://xg.zhihu.com/plugin/6660512696698bbec162e7990f655c26?BIZ=ECOMMERCE"
    ]


def test_short_url_text_is_kept() -> None:
    rendered = h.render('<p><a href="https://copyblogger.com/">https://copyblogger.com</a></p>')
    assert rendered.plain == "https://copyblogger.com"


def test_human_readable_link_text_is_kept() -> None:
    rendered = h.render('<p><a href="https://www.zhihu.com/question/1">京东优惠链接</a></p>')
    assert rendered.plain == "京东优惠链接"


def test_shorten_url_text_keeps_first_path_segment() -> None:
    assert h.shorten_url_text("https://github.com/forthespada/CS-Books") == (
        "https://github.com/forthespada…"
    )


def test_link_has_no_underline_and_does_not_leak() -> None:
    """网页端的链接没有下划线；而且链接样式只能作用于锚内部。"""
    art = h.render('<p><a href="https://a.com">了解更多</a> 后面的正文</p>')
    linked = [
        (art.plain[span.start : span.end], span.style)
        for span in art.spans
        if span.style and span.style.link
    ]
    assert [text for text, _ in linked] == ["了解更多"]
    assert linked[0][1].underline is not True
    # 链接之后的文字不能被带上链接样式
    tail = art.plain.index("后面的正文")
    assert all(span.end <= tail for span in art.spans if span.style and span.style.link)


def test_paywall_hint_says_browser_instead_of_app() -> None:
    """盐选付费内容的收尾提示原本是给手机 App 的，桌面端要改成浏览器。"""
    html = (
        "<p>正文</p>"
        "<div><b>使用 App 查看完整内容</b>"
        "<p>目前，该付费内容的完整版仅支持在 App 中查看</p>"
        '<a href="https://oia.zhihu.com/answer/1952238672/" class="internal">🔗App 内查看</a></div>'
    )
    text = h.render(html).plain
    assert "使用浏览器查看完整内容" in text
    assert "仅支持在浏览器中查看" in text
    assert "浏览器内查看" in text
    assert "App" not in text


def test_ordinary_app_mentions_are_untouched() -> None:
    text = h.render("<p>我平时用知乎 App 看东西，网页版也能凑合。</p>").plain
    assert "知乎 App 看东西" in text


def test_oia_answer_link_points_to_web_answer() -> None:
    """付费内容的按钮指向 oia 的 App 落地页，要换成正常回答页。"""
    assert (
        h.real_url("https://oia.zhihu.com/answer/3634556275/")
        == "https://www.zhihu.com/answer/3634556275"
    )


def test_appview_links_point_to_normal_pages() -> None:
    assert h.real_url("https://www.zhihu.com/appview/answer/1") == "https://www.zhihu.com/answer/1"
    assert h.real_url("https://www.zhihu.com/appview/p/2/") == "https://zhuanlan.zhihu.com/p/2"


def test_emoji_are_stripped_from_body() -> None:
    """emoji 在终端里宽度不可靠（会压住后面的字），正文里统一去掉。"""
    text = h.render("<p>✅ 好❌ 坏 🇧🇷 😱 ❤️ 文本</p>").plain
    for ch in ("✅", "❌", "🇧🇷", "😱", "❤"):
        assert ch not in text
    assert "好" in text and "坏" in text and "文本" in text


def test_emoji_in_links_and_bold_are_stripped() -> None:
    """链接文字、加粗里的 emoji 同样去掉，不能影响链接本身。"""
    text = h.render('<p><b>😱加粗</b> <a href="https://example.com">🔗链接</a></p>')
    plain = text.plain
    assert "🔗" not in plain and "😱" not in plain
    assert "加粗" in plain and "链接" in plain
    assert any(span.style and span.style.link for span in text.spans), "链接不能丢"
