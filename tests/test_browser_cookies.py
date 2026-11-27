"""浏览器 Cookie 导入：文本解析、跨平台发现、解密、诊断。"""

from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest

from zhtui.auth import browser_cookies as bc
from zhtui.auth.browser_cookies import (
    BrowserProfile,
    import_browser_cookies,
    import_from_browsers,
    parse_cookie_text,
)

# ---------------------------------------------------------------- 粘贴文本解析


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


# ---------------------------------------------------------------- 发现浏览器


def _make_chromium_db(path: Path, rows: list[tuple[str, str, str, bytes]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)"
    )
    conn.executemany("INSERT INTO cookies VALUES (?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def _make_firefox_db(path: Path, rows: list[tuple[str, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE moz_cookies (host TEXT, name TEXT, value TEXT)")
    conn.executemany("INSERT INTO moz_cookies VALUES (?, ?, ?)", rows)
    conn.commit()
    conn.close()


def test_discover_finds_network_and_legacy_layouts(tmp_path, monkeypatch) -> None:
    root = tmp_path / "User Data"
    _make_chromium_db(
        root / "Default/Network/Cookies", [(".zhihu.com", "z_c0", "plain", b"")]
    )
    _make_chromium_db(root / "Profile 1/Cookies", [(".zhihu.com", "z_c0", "old", b"")])
    ff = tmp_path / "Firefox/Profiles/abc.default"
    _make_firefox_db(ff / "cookies.sqlite", [(".zhihu.com", "z_c0", "ff")])

    monkeypatch.setattr(bc, "chromium_roots", lambda: [("Chrome", root, "")])
    monkeypatch.setattr(bc, "firefox_roots", lambda: [("Firefox", ff.parent)])

    profiles = bc.discover_profiles()
    names = sorted((p.browser, p.label) for p in profiles)
    assert names == [("Chrome", "Default"), ("Chrome", "Profile 1"), ("Firefox", "abc.default")]


def test_discover_checks_root_itself_for_opera_layout(tmp_path, monkeypatch) -> None:
    root = tmp_path / "Opera Stable"
    _make_chromium_db(root / "Network/Cookies", [(".zhihu.com", "z_c0", "p", b"")])
    monkeypatch.setattr(bc, "chromium_roots", lambda: [("Opera", root, "")])
    monkeypatch.setattr(bc, "firefox_roots", lambda: [])

    profiles = bc.discover_profiles()
    assert [p.browser for p in profiles] == ["Opera"]
    assert profiles[0].label == ""


# ---------------------------------------------------------------- 解密


def test_v10_gcm_windows_roundtrip() -> None:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes(range(32))
    nonce = bytes(range(12))
    host = ".zhihu.com"
    payload = hashlib.sha256(host.encode()).digest() + b"secret-value"
    blob = b"v10" + nonce + AESGCM(key).encrypt(nonce, payload, None)

    value, reason = bc.decrypted_value(blob, key, host=host, platform="win32")
    assert (value, reason) == ("secret-value", "")


def test_v10_cbc_macos_roundtrip() -> None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key = bytes(range(16))
    payload = b"secret-value"
    pad = 16 - len(payload) % 16
    padded = payload + bytes([pad]) * pad
    encryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    blob = b"v10" + encryptor.update(padded) + encryptor.finalize()

    value, reason = bc.decrypted_value(blob, key, host=".zhihu.com", platform="darwin")
    assert (value, reason) == ("secret-value", "")


def test_v20_is_reported_as_undecryptable() -> None:
    value, reason = bc.decrypted_value(b"v20" + b"\x00" * 40, b"k" * 32, platform="win32")
    assert value == ""
    assert reason == "v20"


def test_plain_value_passes_through() -> None:
    assert bc.decrypted_value(b"plain-cookie", None) == ("plain-cookie", "")


# ---------------------------------------------------------------- 汇总与诊断


def test_import_from_browsers_returns_empty_when_none(monkeypatch) -> None:
    monkeypatch.setattr(bc, "discover_profiles", lambda: [])
    cookies, source = import_from_browsers()
    assert cookies == {} and source == ""


def test_firefox_profile_is_read(tmp_path, monkeypatch) -> None:
    db = tmp_path / "cookies.sqlite"
    _make_firefox_db(db, [(".zhihu.com", "z_c0", "ff-session")])
    monkeypatch.setattr(
        bc, "discover_profiles", lambda: [BrowserProfile("Firefox", "firefox", db)]
    )

    report = import_browser_cookies()
    assert report.has_session
    assert report.source == "Firefox"
    assert report.cookies["z_c0"] == "ff-session"


def test_chromium_encrypted_session_is_read(tmp_path, monkeypatch) -> None:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes(range(32))
    nonce = b"\x01" * 12
    blob = b"v10" + nonce + AESGCM(key).encrypt(nonce, b"z-c0-value", None)
    db = tmp_path / "User Data/Default/Network/Cookies"
    _make_chromium_db(
        db,
        [
            (".zhihu.com", "z_c0", "", blob),
            (".zhihu.com", "_xsrf", "xsrf-plain", b""),
        ],
    )
    profile = BrowserProfile("Chrome", "chromium", db, root=tmp_path / "User Data")

    monkeypatch.setattr(bc, "discover_profiles", lambda: [profile])
    monkeypatch.setattr(bc, "chromium_key", lambda _profile: (key, ""))

    report = import_browser_cookies()
    assert report.cookies["z_c0"] == "z-c0-value"
    assert report.cookies["_xsrf"] == "xsrf-plain"
    assert report.source == "Chrome"


def test_locked_database_is_reported_not_raised(tmp_path, monkeypatch) -> None:
    db = tmp_path / "User Data/Default/Network/Cookies"
    _make_chromium_db(db, [(".zhihu.com", "z_c0", "x", b"")])
    profile = BrowserProfile("Edge", "chromium", db, root=tmp_path / "User Data")

    def deny(*_args, **_kwargs):
        raise PermissionError(13, "被别的进程占用")

    monkeypatch.setattr(bc, "discover_profiles", lambda: [profile])
    monkeypatch.setattr(bc.shutil, "copyfile", deny)

    report = import_browser_cookies()
    assert report.cookies == {}
    assert any("Edge" in item and "占用" in item for item in report.locked)
    assert "占用" in report.summary()


def test_v20_cookie_yields_actionable_summary(tmp_path, monkeypatch) -> None:
    db = tmp_path / "User Data/Default/Network/Cookies"
    _make_chromium_db(db, [(".zhihu.com", "z_c0", "", b"v20" + b"\x00" * 32)])
    profile = BrowserProfile("Chrome", "chromium", db, root=tmp_path / "User Data")

    monkeypatch.setattr(bc, "discover_profiles", lambda: [profile])
    monkeypatch.setattr(bc, "chromium_key", lambda _profile: (b"k" * 32, ""))

    report = import_browser_cookies()
    assert not report.has_session
    assert any("v20" in item for item in report.problems)
    assert "App-Bound" in report.summary()


def test_discovered_but_logged_out_says_so(tmp_path, monkeypatch) -> None:
    db = tmp_path / "User Data/Default/Network/Cookies"
    _make_chromium_db(db, [(".baidu.com", "BDUSS", "x", b"")])
    profile = BrowserProfile("Chrome", "chromium", db, root=tmp_path / "User Data")

    monkeypatch.setattr(bc, "discover_profiles", lambda: [profile])
    monkeypatch.setattr(bc, "chromium_key", lambda _profile: (b"k" * 32, ""))

    report = import_browser_cookies()
    assert not report.has_session
    assert "没有知乎登录态" in report.summary()


# ---------------------------------------------------------------- Windows DPAPI


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI 只在 Windows 上可用")
def test_windows_local_state_key_is_dpapi_unwrapped(tmp_path: Path) -> None:
    """Local State 里的密钥（DPAPI 保护）要能解出原始 AES 密钥。"""
    import base64
    import json

    key = bytes(range(32))
    state = {
        "os_crypt": {"encrypted_key": base64.b64encode(b"DPAPI" + _dpapi_protect(key)).decode()}
    }
    root = tmp_path / "User Data"
    root.mkdir()
    (root / "Local State").write_text(json.dumps(state), encoding="utf-8")

    profile = BrowserProfile("Chrome", "chromium", root / "Default/Network/Cookies", root=root)
    recovered, reason = bc.chromium_key(profile)
    assert reason == ""
    assert recovered == key


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI 只在 Windows 上可用")
def test_windows_end_to_end_local_state_to_cookie(tmp_path: Path, monkeypatch) -> None:
    """Windows 全链路：Local State 密钥 → DPAPI → AES-GCM → 读出 z_c0。"""
    import base64
    import json

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes(range(32))
    root = tmp_path / "User Data"
    root.mkdir()
    state = {
        "os_crypt": {"encrypted_key": base64.b64encode(b"DPAPI" + _dpapi_protect(key)).decode()}
    }
    (root / "Local State").write_text(json.dumps(state), encoding="utf-8")

    nonce = b"\x02" * 12
    blob = b"v10" + nonce + AESGCM(key).encrypt(nonce, b"real-session", None)
    _make_chromium_db(
        root / "Default/Network/Cookies", [(".zhihu.com", "z_c0", "", blob)]
    )

    monkeypatch.setattr(bc, "chromium_roots", lambda: [("Chrome", root, "")])
    monkeypatch.setattr(bc, "firefox_roots", lambda: [])

    report = import_browser_cookies()
    assert report.has_session
    assert report.source == "Chrome"
    assert report.cookies["z_c0"] == "real-session"


def _dpapi_protect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)
    )
    assert ok, "CryptProtectData 失败"
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))
