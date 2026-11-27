"""从本机浏览器里读知乎 cookie（Windows / macOS / Linux 通用）。

两条技术路线：

- **Firefox 系**（Firefox / Zen / LibreWolf）：`cookies.sqlite` 里是明文，直接查。
- **Chromium 系**（Chrome / Edge / Brave / Vivaldi / Chromium / Opera / Arc …）：
  `Cookies` 库的 `encrypted_value` 是加密的，各平台解法和密钥来源不同：

  | 平台 | 密钥 | 算法 |
  |---|---|---|
  | Windows | `Local State` 里 `os_crypt.encrypted_key`（DPAPI 保护）解出 32 字节 | AES-256-GCM，nonce 在 `v10` 后 12 字节 |
  | macOS | 钥匙串 `"<Browser> Safe Storage"` → PBKDF2-SHA1(1003 轮) 16 字节 | AES-128-CBC，iv 为 16 个空格 |
  | Linux | `"peanuts"` → PBKDF2-SHA1(1 轮) 16 字节 | AES-128-CBC，同上 |

  新版 Chrome（≥ 127）在 Windows 上用 v20 App-Bound 加密，密钥被绑在浏览器进程上，
  属于官方设计的"防导出"，离线解不开 —— 这种情况会明确报告，引导用户改用粘贴 Cookie。

读不到绝不抛异常：返回空 cookie 字典 + 人类可读的原因，由调用方提示用户。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

ZHIHU_HOST = "zhihu.com"
LOGIN_COOKIE = "z_c0"

# 20 分钟；SQLite 复制 + 解密很快，这里只防个别机器上磁盘卡住
_COPY_TIMEOUT = 20


# ---------------------------------------------------------------- 解析粘贴文本


_CURL_COOKIE_PATTERNS = (
    # curl -b '...' / --cookie '...'
    re.compile(r"(?:--cookie|-b)\s+(['\"])(?P<value>.*?)\1", re.DOTALL),
    # curl -H 'cookie: ...' / --header "Cookie: ..."
    re.compile(
        r"(?:--header|-H)\s+(['\"])\s*cookie:\s*(?P<value>.*?)\1",
        re.DOTALL | re.IGNORECASE,
    ),
    # 直接是 "cookie: ..." 一行
    re.compile(r"cookie:\s*(?P<value>[^\r\n]+)", re.IGNORECASE),
)


def parse_cookie_text(raw: str) -> dict[str, str]:
    """把各种常见粘贴格式统一解析成 cookie 字典。

    支持：
    - `a=1; b=2`（Cookie 头）
    - `Cookie: a=1; b=2`
    - curl 命令：`-b 'a=1'`、`-H 'cookie: a=1'`、`--cookie`、`--header`
    - Chrome / Firefox「Copy as cURL」的多行输出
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
            return {
                str(k): str(v)
                for k, v in data.items()
                if isinstance(v, (str, int, float))
            }

    header = text
    for pattern in _CURL_COOKIE_PATTERNS:
        match = pattern.search(text)
        if match:
            header = match.group("value")
            break

    return _split_cookie_header(header)


def _split_cookie_header(header: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in re.split(r"[;\n]", header):
        part = part.strip().strip("'\"")
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip().strip("'\"")
        value = value.strip().strip("'\"")
        # 名字里出现空白说明这是被截断的 URL / 参数，不是 cookie
        if not name or re.search(r"\s", name) or name.lower().startswith("host"):
            continue
        cookies[name] = value
    return cookies


# ---------------------------------------------------------------- 浏览器发现


@dataclass(slots=True)
class BrowserProfile:
    """一个可读的 cookie 数据库。"""

    browser: str
    kind: str  # "chromium" | "firefox"
    db: Path
    root: Path | None = None  # chromium：User Data 根（放 Local State 的地方）
    key_service: str = ""  # macOS：钥匙串里的 service 名
    label: str = ""

    @property
    def display(self) -> str:
        return f"{self.browser} ({self.label})" if self.label else self.browser


def _appdata(roaming: bool = True) -> Path:
    name = "APPDATA" if roaming else "LOCALAPPDATA"
    fallback = Path.home() / "AppData" / ("Roaming" if roaming else "Local")
    return Path(os.environ.get(name) or fallback)


def chromium_roots() -> list[tuple[str, Path, str]]:
    """(浏览器名, User Data 根, macOS 钥匙串 service)。"""
    if sys.platform == "win32":
        local, roaming = _appdata(False), _appdata(True)
        return [
            ("Chrome", local / "Google/Chrome/User Data", ""),
            ("Edge", local / "Microsoft/Edge/User Data", ""),
            ("Brave", local / "BraveSoftware/Brave-Browser/User Data", ""),
            ("Vivaldi", local / "Vivaldi/User Data", ""),
            ("Chromium", local / "Chromium/User Data", ""),
            ("Opera", roaming / "Opera Software/Opera Stable", ""),
            ("Opera GX", roaming / "Opera Software/Opera GX Stable", ""),
            ("360 极速", local / "360Chrome/Chrome/User Data", ""),
        ]
    if sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
        return [
            ("Chrome", base / "Google/Chrome", "Chrome Safe Storage"),
            ("Edge", base / "Microsoft Edge", "Microsoft Edge Safe Storage"),
            ("Brave", base / "BraveSoftware/Brave-Browser", "Brave Safe Storage"),
            ("Vivaldi", base / "Vivaldi", "Vivaldi Safe Storage"),
            ("Chromium", base / "Chromium", "Chromium Safe Storage"),
            ("Arc", base / "Arc/User Data", "Arc Safe Storage"),
            ("Opera", base / "com.operasoftware.Opera", "Opera Safe Storage"),
        ]
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return [
        ("Chrome", base / "google-chrome", ""),
        ("Edge", base / "microsoft-edge", ""),
        ("Brave", base / "BraveSoftware/Brave-Browser", ""),
        ("Vivaldi", base / "vivaldi", ""),
        ("Chromium", base / "chromium", ""),
        ("Opera", base / "opera", ""),
    ]


def firefox_roots() -> list[tuple[str, Path]]:
    """(浏览器名, Profiles 目录)。"""
    if sys.platform == "win32":
        roaming = _appdata(True)
        return [
            ("Firefox", roaming / "Mozilla/Firefox/Profiles"),
            ("Zen", roaming / "zen/Profiles"),
            ("LibreWolf", roaming / "librewolf/Profiles"),
        ]
    if sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
        return [
            ("Firefox", base / "Firefox/Profiles"),
            ("Zen", base / "zen/Profiles"),
            ("LibreWolf", base / "librewolf/Profiles"),
        ]
    home = Path.home()
    return [
        ("Firefox", home / ".mozilla/firefox"),
        ("Zen", home / ".zen"),
        ("LibreWolf", home / ".librewolf"),
    ]


def _looks_like_profile(path: Path) -> bool:
    """Chromium 的 profile 目录：Default / Profile N / Guest Profile，或带 Preferences。"""
    if path.name in {"Default", "Guest Profile"} or re.fullmatch(r"Profile \d+", path.name):
        return True
    return (path / "Preferences").is_file()


def _chromium_dbs(root: Path) -> Iterator[tuple[Path, str]]:
    """给定 User Data 根，产出 (cookie 库, profile 名)。

    根目录本身也算一个 profile —— Opera 这类把 Cookies 直接放在根下面。
    """
    profiles = [root]
    try:
        profiles += [p for p in sorted(root.iterdir()) if p.is_dir() and _looks_like_profile(p)]
    except OSError:
        pass
    for profile in profiles:
        for relative in ("Network/Cookies", "Cookies"):
            db = profile / relative
            if db.is_file():
                yield db, ("" if profile == root else profile.name)
                break


def discover_profiles() -> list[BrowserProfile]:
    """扫描本机所有支持的浏览器 profile（不读内容，只找库）。"""
    found: list[BrowserProfile] = []
    for browser, root, service in chromium_roots():
        if not root.is_dir():
            continue
        for db, label in _chromium_dbs(root):
            found.append(
                BrowserProfile(
                    browser=browser,
                    kind="chromium",
                    db=db,
                    root=root,
                    key_service=service,
                    label=label,
                )
            )
    for browser, root in firefox_roots():
        if not root.is_dir():
            continue
        try:
            profiles = sorted(root.iterdir())
        except OSError:
            continue
        for profile in profiles:
            db = profile / "cookies.sqlite"
            if db.is_file():
                found.append(
                    BrowserProfile(
                        browser=browser,
                        kind="firefox",
                        db=db,
                        label=profile.name,
                    )
                )
    return found


# ---------------------------------------------------------------- SQLite 读取


def _copy_database(db: Path) -> Path | None:
    """复制一份再读，绕开浏览器的写锁。被独占时返回 None。"""
    fd, name = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    tmp = Path(name)
    try:
        shutil.copyfile(db, tmp)
    except OSError:
        tmp.unlink(missing_ok=True)
        return None
    return tmp


def _query(db: Path, sql: str, params: tuple) -> list[tuple] | None:
    """None = 库被浏览器锁住；[] = 能读但没有匹配行。"""
    tmp = _copy_database(db)
    if tmp is None:
        return None
    try:
        conn = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


# ---------------------------------------------------------------- 解密


def _aes_cbc_decrypt(key: bytes, payload: bytes, iv: bytes = b" " * 16) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    data = decryptor.update(payload) + decryptor.finalize()
    if data:
        pad = data[-1]
        if 1 <= pad <= 16:
            data = data[:-pad]
    return data


def _aes_gcm_decrypt(key: bytes, payload: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce, ciphertext = payload[:12], payload[12:]
    return AESGCM(key).decrypt(nonce, ciphertext, None)


def _strip_domain_hash(data: bytes, host: str) -> bytes:
    """新版 Chromium 在明文前塞 32 字节 SHA256(host_key)，能对上才剥掉。"""
    if host and len(data) > 32:
        if hashlib.sha256(host.encode()).digest() == data[:32]:
            return data[32:]
    return data


def decrypted_value(
    blob: bytes, key: bytes | None, *, host: str = "", platform: str | None = None
) -> tuple[str, str]:
    """解开一个 encrypted_value，返回 (明文, 失败原因)。成功时原因为空串。"""
    platform = platform or sys.platform
    blob = bytes(blob or b"")
    if not blob:
        return "", ""

    prefix = blob[:3]
    if prefix not in (b"v10", b"v11", b"v20"):
        # 没加密的明文字段
        return blob.decode("utf-8", "ignore"), ""

    if prefix == b"v20":
        return "", "v20"

    if key is None:
        return "", "no-key"

    try:
        if platform == "win32":
            data = _aes_gcm_decrypt(key, blob[3:])
        else:
            data = _aes_cbc_decrypt(key, blob[3:])
    except ImportError:
        return "", "no-cryptography"
    except Exception:
        return "", "bad-key"

    return _strip_domain_hash(data, host).decode("utf-8", "ignore"), ""


# ---------------------------------------------------------------- 各平台密钥


def _dpapi_unprotect(data: bytes) -> bytes | None:
    """Windows DPAPI 解密（当前用户上下文）。"""
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return None

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    def make_blob(raw: bytes) -> tuple[DATA_BLOB, ctypes.Array]:
        buffer = ctypes.create_string_buffer(raw, len(raw))
        blob = DATA_BLOB(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        return blob, buffer

    source, _keep = make_blob(data)
    target = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)
    )
    if not ok:
        return None
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))


def _keychain_password(service: str) -> str | None:
    """macOS：从钥匙串取浏览器的加密口令（首次可能弹一次授权框）。"""
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-w", "-s", service],
            capture_output=True,
            text=True,
            timeout=_COPY_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def chromium_key(profile: BrowserProfile) -> tuple[bytes | None, str]:
    """返回 (密钥, 失败原因)。"""
    if sys.platform == "win32":
        root = profile.root
        if root is None:
            return None, "no-root"
        try:
            state = json.loads((root / "Local State").read_text("utf-8", "ignore"))
            encoded = state.get("os_crypt", {}).get("encrypted_key")
        except (OSError, ValueError):
            return None, "no-local-state"
        if not isinstance(encoded, str) or not encoded:
            return None, "no-key"
        try:
            blob = base64.b64decode(encoded)
        except ValueError:
            return None, "bad-key"
        if blob.startswith(b"DPAPI"):
            blob = blob[5:]
        key = _dpapi_unprotect(blob)
        return (key, "") if key else (None, "dpapi-failed")

    if sys.platform == "darwin":
        password = _keychain_password(profile.key_service or "Chrome Safe Storage")
        if not password:
            return None, "no-keychain"
        return (
            hashlib.pbkdf2_hmac("sha1", password.encode(), b"saltysalt", 1003, 16),
            "",
        )

    # Linux
    return hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, 16), ""


# ---------------------------------------------------------------- 读取 + 汇总

_REASON_TEXT = {
    "v20": "cookie 是 v20 App-Bound 加密（浏览器反导出机制），离线解不开 → 请按 c 粘贴 Cookie，或改用 Firefox 登录",
    "no-key": "读不到解密密钥",
    "no-keychain": "钥匙串里没有解密口令（首次请在弹窗里点“允许”）",
    "no-local-state": "缺少 Local State（密钥文件）",
    "dpapi-failed": "DPAPI 解密密钥失败",
    "bad-key": "密钥格式不对或解密结果异常",
    "no-cryptography": "缺少 cryptography 依赖",
    "no-root": "找不到浏览器数据目录",
}


@dataclass(slots=True)
class BrowserReport:
    """一次浏览器导入的结果与诊断信息。"""

    cookies: dict[str, str] = field(default_factory=dict)
    source: str = ""
    found: list[str] = field(default_factory=list)
    locked: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    has_session: bool = False

    def summary(self) -> str:
        """给用户看的一句话（失败时说明原因）。"""
        parts: list[str] = []
        if self.has_session:
            return f"已从 {self.source} 读取登录态"
        if not self.found:
            return "没找到任何浏览器的 cookie 库（Chrome / Edge / Firefox 都未安装或未登录）"
        parts.extend(self.locked)
        parts.extend(self.problems)
        if not parts:
            parts.append("浏览器里没有知乎登录态（先在该浏览器登录 zhihu.com）")
        return "；".join(parts)


def _read_firefox(profile: BrowserProfile, report: BrowserReport) -> dict[str, str]:
    rows = _query(
        profile.db,
        "SELECT name, value FROM moz_cookies WHERE host LIKE ?",
        (f"%{ZHIHU_HOST}",),
    )
    if rows is None:
        report.locked.append(f"{profile.display}：数据库被占用（关掉浏览器再试）")
        return {}
    return {str(name): str(value) for name, value in rows}


def _read_chromium(
    profile: BrowserProfile, report: BrowserReport, key_cache: dict[Path, tuple]
) -> dict[str, str]:
    rows = _query(
        profile.db,
        "SELECT name, value, encrypted_value, host_key FROM cookies WHERE host_key LIKE ?",
        (f"%{ZHIHU_HOST}",),
    )
    if rows is None:
        report.locked.append(f"{profile.display}：数据库被占用（关掉浏览器再试）")
        return {}

    cookies: dict[str, str] = {}
    for name, value, encrypted, host in rows:
        if value:
            cookies[str(name)] = str(value)
            continue
        if not encrypted:
            continue
        if profile.root not in key_cache:
            key_cache[profile.root] = chromium_key(profile)
        key, reason = key_cache[profile.root]
        plain, why = decrypted_value(encrypted, key, host=str(host or ""))
        if plain:
            cookies[str(name)] = plain
        elif why:
            detail = _REASON_TEXT.get(why, why)
            note = f"{profile.display}：{detail}"
            if note not in report.problems:
                report.problems.append(note)
    return cookies


def import_browser_cookies() -> BrowserReport:
    """扫描所有浏览器，返回第一个带有效登录态的（附完整诊断）。"""
    report = BrowserReport()
    profiles = discover_profiles()
    report.found = [p.display for p in profiles]
    if not profiles:
        return report

    key_cache: dict[Path | None, tuple] = {}
    for profile in profiles:
        if profile.kind == "firefox":
            cookies = _read_firefox(profile, report)
        else:
            cookies = _read_chromium(profile, report, key_cache)
        if cookies.get(LOGIN_COOKIE):
            report.cookies = cookies
            report.source = profile.browser
            report.has_session = True
            return report
    return report


def import_from_browsers() -> tuple[dict[str, str], str]:
    """兼容旧接口：(cookies, 浏览器名)。"""
    report = import_browser_cookies()
    return report.cookies, report.source
