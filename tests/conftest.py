"""所有测试共用：隔离配置/缓存目录，默认不发真实网络请求。"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ZHTUI_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ZHTUI_CACHE_DIR", str(tmp_path / "cache"))
    # 不要读到本机真实的 pyzhihu-cli 登录态
    monkeypatch.setattr("zhtui.session.CLI_COOKIE_FILE", tmp_path / "no-cli.json")
    # 主屏默认不请求热榜；需要数据的测试自己再 patch
    monkeypatch.setattr("zhtui.ui.home.fetch_hot", lambda client, limit=50: [])
    monkeypatch.setattr(
        "zhtui.ui.home.fetch_recommend", lambda client, next_url=None, limit=10: ([], None)
    )
    return tmp_path
