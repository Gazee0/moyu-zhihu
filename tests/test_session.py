"""登录态存储：解析、往返、导入、权限。"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from zhtui import session as session_mod
from zhtui.session import (
    Session,
    clear_session,
    load_session,
    parse_cookie_string,
    save_session,
    session_file,
)

COOKIES = {"z_c0": "zc0-value", "_xsrf": "xsrf-value", "d_c0": "dc0-value"}


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(session_mod, "CLI_COOKIE_FILE", tmp_path / "no-cli.json")
    return tmp_path


def test_parse_cookie_string() -> None:
    assert parse_cookie_string("a=1; b=2 ;; c=3=4") == {"a": "1", "b": "2", "c": "3=4"}
    assert parse_cookie_string("") == {}


def test_roundtrip_saves_and_loads() -> None:
    save_session(COOKIES, {"name": "测试用户"})
    loaded = load_session()
    assert loaded is not None
    assert loaded.cookies == COOKIES
    assert loaded.name == "测试用户"
    assert loaded.valid_shape


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows 的 os.chmod 不映射 POSIX 权限位，stat 读回来是 0666",
)
def test_file_permissions_are_0600() -> None:
    save_session(COOKIES, {})
    mode = stat.S_IMODE(os.stat(session_file()).st_mode)
    assert mode == 0o600


def test_missing_file_returns_none(tmp_path: Path) -> None:
    assert load_session() is None


def test_imports_from_zhihu_cli_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = tmp_path / "cookies.json"
    cli.write_text(json.dumps({"cookies": COOKIES}), encoding="utf-8")
    monkeypatch.setattr(session_mod, "CLI_COOKIE_FILE", cli)

    imported = load_session()
    assert imported is not None
    assert imported.source == "zhihu-cli"
    # 导入后落成自己的文件，第二次就是 own
    assert session_file().exists()
    assert load_session().source == "own"


def test_incomplete_cookie_file_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = tmp_path / "cookies.json"
    cli.write_text(json.dumps({"cookies": {"_xsrf": "x"}}), encoding="utf-8")
    monkeypatch.setattr(session_mod, "CLI_COOKIE_FILE", cli)
    assert load_session() is None


def test_corrupt_session_file_does_not_crash(tmp_path: Path) -> None:
    session_file().parent.mkdir(parents=True, exist_ok=True)
    session_file().write_text("{broken", encoding="utf-8")
    assert load_session() is None


def test_clear_session_only_removes_own_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = tmp_path / "cookies.json"
    cli.write_text(json.dumps({"cookies": COOKIES}), encoding="utf-8")
    monkeypatch.setattr(session_mod, "CLI_COOKIE_FILE", cli)

    save_session(COOKIES, {})
    clear_session()
    assert not session_file().exists()
    assert cli.exists(), "不能动 pyzhihu-cli 的登录态"


def test_session_cookie_string() -> None:
    assert Session(cookies={"a": "1", "b": "2"}).cookie_string == "a=1; b=2"


def test_logout_blocks_cli_auto_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """登出后再启动，不能又被 pyzhihu-cli 的 cookie 自动登录。"""
    cli = tmp_path / "cookies.json"
    cli.write_text(json.dumps({"cookies": COOKIES}), encoding="utf-8")
    monkeypatch.setattr(session_mod, "CLI_COOKIE_FILE", cli)

    save_session(COOKIES, {})
    clear_session()
    assert load_session() is None, "登出后不应再导入"

    # 重新登录后恢复正常
    save_session(COOKIES, {})
    assert load_session() is not None
