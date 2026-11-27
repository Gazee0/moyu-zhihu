"""浏览器 Cookie 导入：文本解析 + 登录态读取入口。"""

from __future__ import annotations

import pytest

from zhtui.auth.browser_cookies import import_from_browsers, parse_cookie_text


def test_parse_plain_cookie_header() -> None:
    assert parse_cookie_text("z_c0=abc; _xsrf=1") == {"z_c0": "abc", "_xsrf": "1"}


def test_parse_cookie_prefix() -> None:
    assert parse_cookie_text("Cookie: z_c0=abc; d_c0=2") == {"z_c0": "abc", "d_c0": "2"}


def test_parse_curl_command() -> None:
    raw = "curl --url 'https://www.zhihu.com/api' \\\n-b 'z_c0=abc; _xsrf=x' \\\n-H 'accept: */*'"
    assert parse_cookie_text(raw) == {"z_c0": "abc", "_xsrf": "x"}


def test_parse_json_export() -> None:
    assert parse_cookie_text('{"cookies": {"z_c0": "abc"}}') == {"z_c0": "abc"}
    assert parse_cookie_text('{"z_c0": "abc", "d_c0": "d"}') == {"z_c0": "abc", "d_c0": "d"}


def test_parse_empty() -> None:
    assert parse_cookie_text("   ") == {}


def test_import_from_browsers_returns_empty_when_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("zhtui.auth.browser_cookies.read_firefox_cookies", lambda: {})
    monkeypatch.setattr("zhtui.auth.browser_cookies.read_chrome_cookies", lambda: {})
    cookies, source = import_from_browsers()
    assert cookies == {} and source == ""


def test_chrome_decrypt_roundtrip(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """给定密钥时，v10 密文应能解出 cookie 值。"""
    import sqlite3
    import subprocess

    from zhtui.auth import browser_cookies as bc

    key = bytes(range(16))
    iv = b" " * 16
    import hashlib

    payload = hashlib.sha256(b".zhihu.com").digest()[:32] + b"secret-value"
    enc = subprocess.run(
        ["openssl", "enc", "-aes-128-cbc", "-K", key.hex(), "-iv", iv.hex()],
        input=payload,
        capture_output=True,
    ).stdout

    db = tmp_path / "Cookies"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)")
    conn.execute(
        "INSERT INTO cookies VALUES ('.zhihu.com', 'z_c0', '', ?)",
        (b"v10" + enc,),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(bc, "_chrome_profiles", lambda: [db])
    monkeypatch.setattr(bc, "_chrome_key", lambda: key)
    assert bc.read_chrome_cookies().get("z_c0") == "secret-value"
