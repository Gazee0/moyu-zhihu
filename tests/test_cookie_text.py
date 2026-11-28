"""粘贴 Cookie 的文本解析（Cookie 头 / curl / JSON）。"""

from __future__ import annotations

from zhtui.auth.cookie_text import parse_cookie_text


def test_parse_plain_cookie_header() -> None:
    assert parse_cookie_text("z_c0=abc; _xsrf=1") == {"z_c0": "abc", "_xsrf": "1"}


def test_parse_cookie_prefix() -> None:
    assert parse_cookie_text("Cookie: z_c0=abc; d_c0=2") == {"z_c0": "abc", "d_c0": "2"}


def test_parse_curl_command() -> None:
    raw = "curl --url 'https://www.zhihu.com/api' \\\n-b 'z_c0=abc; _xsrf=x' \\\n-H 'accept: */*'"
    assert parse_cookie_text(raw) == {"z_c0": "abc", "_xsrf": "x"}


def test_parse_curl_copy_as_curl_with_cookie_header() -> None:
    """Chrome「Copy as cURL」把 cookie 放在 -H 里，不能被 URL 污染。"""
    raw = (
        "curl 'https://www.zhihu.com/api/v4/me' \\\n"
        "  -H 'accept: */*' \\\n"
        "  -H 'cookie: z_c0=abc; _xsrf=x; d_c0=d' \\\n"
        "  -H 'user-agent: Mozilla/5.0' \\\n"
        "  --compressed"
    )
    assert parse_cookie_text(raw) == {"z_c0": "abc", "_xsrf": "x", "d_c0": "d"}


def test_parse_curl_header_without_quotes() -> None:
    raw = "curl https://www.zhihu.com -H cookie:z_c0=abc"
    assert parse_cookie_text(raw).get("z_c0") == "abc"


def test_parse_json_export() -> None:
    assert parse_cookie_text('{"cookies": {"z_c0": "abc"}}') == {"z_c0": "abc"}
    assert parse_cookie_text('{"z_c0": "abc", "d_c0": "d"}') == {"z_c0": "abc", "d_c0": "d"}


def test_parse_empty() -> None:
    assert parse_cookie_text("   ") == {}


def test_parse_ignores_junk_names() -> None:
    """带空格的东西是 URL 残渣，不是 cookie 名。"""
    parsed = parse_cookie_text("https://www.zhihu.com/x z_c0=abc; ok=1")
    assert parsed.get("ok") == "1"
    assert "z_c0" not in parsed
