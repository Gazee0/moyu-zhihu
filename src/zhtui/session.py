"""登录态存储。

- 自己的会话存在 `~/.config/zhtui/session.json`（权限 600）
- 首次运行若没有，自动导入 pyzhihu-cli 的 `~/.zhihu-cli/cookies.json`
- 只读 cookie 名字做判断，不打印任何 cookie 值
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import config_dir

REQUIRED_COOKIES = ("z_c0",)

# pyzhihu-cli 的默认落盘位置，用于首次导入
CLI_COOKIE_FILE = Path.home() / ".zhihu-cli" / "cookies.json"


def session_file() -> Path:
    return config_dir() / "session.json"


def logout_marker() -> Path:
    """登出标记：存在时不自动导入 pyzhihu-cli 的登录态。"""
    return config_dir() / "logged_out"


def parse_cookie_string(raw: str) -> dict[str, str]:
    """解析 `a=1; b=2` 形式的 Cookie 头。"""
    out: dict[str, str] = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name:
            out[name] = value
    return out


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@dataclass(slots=True)
class Session:
    """一份登录态。user 是从 /api/v4/me 拿到的精简信息。"""

    cookies: dict[str, str] = field(default_factory=dict)
    user: dict[str, Any] = field(default_factory=dict)
    source: str = "own"

    @property
    def cookie_string(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    @property
    def name(self) -> str:
        name = self.user.get("name")
        return str(name) if name else "已登录"

    @property
    def valid_shape(self) -> bool:
        """结构上算不算登录态（不联网校验）。"""
        return bool(self.cookies.get("z_c0"))

    def save(self) -> None:
        """原子写入并收紧权限。"""
        path = session_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        payload = json.dumps(
            {"cookies": self.cookies, "user": self.user, "source": self.source},
            ensure_ascii=False,
            indent=2,
        )
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)


def load_session(*, import_cli: bool = True) -> Session | None:
    """按优先级取登录态：自己的文件 → pyzhihu-cli 导入。"""
    data = _load_json(session_file())
    if data:
        cookies = data.get("cookies")
        if isinstance(cookies, dict) and cookies.get("z_c0"):
            user = data.get("user") if isinstance(data.get("user"), dict) else {}
            return Session(
                cookies={str(k): str(v) for k, v in cookies.items()},
                user=user,
                source=str(data.get("source") or "own"),
            )

    if import_cli and not logout_marker().exists():
        cli = _load_json(CLI_COOKIE_FILE)
        if cli:
            cookies = cli.get("cookies")
            if isinstance(cookies, dict) and cookies.get("z_c0"):
                session = Session(
                    cookies={str(k): str(v) for k, v in cookies.items()},
                    source="zhihu-cli",
                )
                # 落盘时记为 own：文件已经是我们自己的了，source 只用于本次提示
                Session(cookies=session.cookies, source="own").save()
                return session
    return None


def save_session(cookies: dict[str, str], user: dict[str, Any] | None = None) -> Session:
    session = Session(cookies=dict(cookies), user=dict(user or {}), source="own")
    session.save()
    try:
        logout_marker().unlink()
    except OSError:
        pass
    return session


def clear_session() -> None:
    """删掉自己的会话文件，并记住"已登出"，不再自动导入 pyzhihu-cli 的。"""
    try:
        session_file().unlink()
    except OSError:
        pass
    try:
        logout_marker().parent.mkdir(parents=True, exist_ok=True)
        logout_marker().write_text("1", encoding="utf-8")
    except OSError:
        pass
