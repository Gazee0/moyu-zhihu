"""从本机浏览器里读知乎 cookie。

优先顺序：
1. Firefox —— cookies.sqlite 明文，直接查
2. Chrome  —— Cookies 库是加密的，用 Keychain 里的 "Chrome Safe Storage"
               派生密钥解密（首次可能弹一次钥匙串授权）
3. Safari  —— binarycookies 受系统保护，暂不支持

读不到就返回 None，由调用方提示用户手动粘贴 Cookie。
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

ZHIHU_HOST = "zhihu.com"


# ---------- 解析用户粘贴的文本 ----------


def parse_cookie_text(raw: str) -> dict[str, str]:
    """把各种常见粘贴格式统一解析成 cookie 字典。

    支持：
    - `a=1; b=2`（Cookie 头）
    - `Cookie: a=1; b=2`
    - curl 命令里的 `-b 'a=1; b=2'`
    - JSON：`{"cookies": {...}}` 或 `{"z_c0": "..."}`
    """
    text = raw.strip()
    if not text:
        return {}

    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            inner = data.get("cookies")
            if isinstance(inner, dict):
                return {str(k): str(v) for k, v in inner.items()}
            return {str(k): str(v) for k, v in data.items() if isinstance(v, (str, int))}

    # curl -b '...' / curl -H 'Cookie: ...'
    if "curl" in text:
        for marker in ("-b ", "--cookie "):
            index = text.find(marker)
            if index != -1:
                rest = text[index + len(marker):].lstrip()
                if rest[:1] in ("'", '"'):
                    quote = rest[0]
                    end = rest.find(quote, 1)
                    if end != -1:
                        text = rest[1:end]
                        break

    if text.lower().startswith("cookie:"):
        text = text[7:].strip()

    cookies: dict[str, str] = {}
    for part in text.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip().strip("'\"")
        if name and not name.lower().startswith("host"):
            cookies[name] = value
    return cookies


# ---------- Firefox ----------


def _firefox_profiles() -> list[Path]:
    roots = [
        Path.home() / "Library/Application Support/Firefox/Profiles",
        Path.home() / ".mozilla/firefox",
    ]
    profiles: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in root.iterdir():
            db = child / "cookies.sqlite"
            if db.is_file():
                profiles.append(db)
    return profiles


def read_firefox_cookies() -> dict[str, str]:
    for db in _firefox_profiles():
        try:
            with _readonly_connection(db) as conn:
                rows = conn.execute(
                    "SELECT name, value FROM moz_cookies WHERE host LIKE ?",
                    (f"%{ZHIHU_HOST}",),
                ).fetchall()
        except sqlite3.Error:
            continue
        cookies = {str(name): str(value) for name, value in rows}
        if cookies.get("z_c0"):
            return cookies
    return {}


# ---------- Chrome ----------


def _chrome_profiles() -> list[Path]:
    root = Path.home() / "Library/Application Support/Google/Chrome"
    if not root.is_dir():
        return []
    found = []
    for child in root.iterdir():
        db = child / "Cookies"
        if db.is_file():
            found.append(db)
    return found


def _chrome_key() -> bytes | None:
    """从 Keychain 取 Chrome 的加密口令，派生 AES 密钥（PBKDF2-SHA1, 1003 轮）。"""
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    password = out.stdout.strip()
    if not password:
        return None
    try:
        import hashlib

        return hashlib.pbkdf2_hmac("sha1", password.encode(), b"saltysalt", 1003, 16)
    except Exception:
        return None


def _chrome_decrypt(blob: bytes, key: bytes, host: str = "") -> str:
    """用 openssl 解 AES-128-CBC（不引入额外依赖）。"""
    if not blob:
        return ""
    if not blob.startswith(b"v10") and not blob.startswith(b"v11"):
        return blob.decode("utf-8", "ignore")
    payload = blob[3:]
    iv = b" " * 16
    proc = subprocess.run(
        [
            "openssl", "enc", "-d", "-aes-128-cbc", "-nopad",
            "-K", key.hex(), "-iv", iv.hex(),
        ],
        input=payload,
        capture_output=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return ""
    data = proc.stdout
    if data:
        pad = data[-1]
        if 1 <= pad <= 16:
            data = data[:-pad]
    # 新版 Chrome 会在明文前塞 32 字节 domain hash：能对上才剥掉
    if len(data) > 32 and host:
        import hashlib

        if hashlib.sha256(host.encode()).digest()[:32] == data[:32]:
            data = data[32:]
    return data.decode("utf-8", "ignore")


def read_chrome_cookies() -> dict[str, str]:
    key = _chrome_key()
    if key is None:
        return {}
    for db in _chrome_profiles():
        try:
            with _readonly_connection(db) as conn:
                rows = conn.execute(
                    "SELECT name, value, encrypted_value, host_key FROM cookies WHERE host_key LIKE ?",
                    (f"%{ZHIHU_HOST}",),
                ).fetchall()
        except sqlite3.Error:
            continue
        cookies: dict[str, str] = {}
        for name, value, encrypted, host in rows:
            if value:
                cookies[str(name)] = str(value)
            elif encrypted:
                plain = _chrome_decrypt(bytes(encrypted), key, str(host))
                if plain:
                    cookies[str(name)] = plain
        if cookies.get("z_c0"):
            return cookies
    return {}


# ---------- 汇总 ----------


def import_from_browsers() -> tuple[dict[str, str], str]:
    """按优先级尝试，返回 (cookies, 来源说明)。"""
    cookies = read_firefox_cookies()
    if cookies.get("z_c0"):
        return cookies, "Firefox"
    cookies = read_chrome_cookies()
    if cookies.get("z_c0"):
        return cookies, "Chrome"
    return {}, ""


# ---------- 工具 ----------


class _readonly_connection:
    """把数据库复制到临时文件再读，避免被浏览器占用锁住。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.tmp: Path | None = None
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        handle, name = tempfile.mkstemp(suffix=".sqlite")
        Path(name).unlink(missing_ok=True)
        shutil.copyfile(self.path, name)
        self.tmp = Path(name)
        self.conn = sqlite3.connect(str(self.tmp))
        return self.conn

    def __exit__(self, *exc) -> None:
        if self.conn is not None:
            self.conn.close()
        if self.tmp is not None:
            self.tmp.unlink(missing_ok=True)
