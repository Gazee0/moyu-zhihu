"""专用浏览器窗口登录（CDP）：发现浏览器、cookie 过滤、轮询流程。"""

from __future__ import annotations

from pathlib import Path

import pytest

from zhtui.auth import browser_window as bw


def test_zhihu_cookies_filters_domain_and_names() -> None:
    raw = [
        {"domain": ".zhihu.com", "name": "z_c0", "value": "abc"},
        {"domain": ".zhihu.com", "name": "_xsrf", "value": "x"},
        {"domain": "www.zhihu.com", "name": "d_c0", "value": "d"},
        {"domain": ".google.com", "name": "NID", "value": "no"},
        {"domain": ".zhihu.com", "name": "", "value": "skip"},
    ]
    assert bw.zhihu_cookies(raw) == {"z_c0": "abc", "_xsrf": "x", "d_c0": "d"}


def test_find_browser_picks_first_existing(tmp_path, monkeypatch) -> None:
    first = tmp_path / "missing.exe"
    second = tmp_path / "chrome.exe"
    second.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        bw, "browser_candidates", lambda: [("Chrome", first), ("Edge", second)]
    )
    assert bw.find_browser() == ("Edge", second)


def test_find_browser_returns_none_when_missing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bw, "browser_candidates", lambda: [("Chrome", tmp_path / "x.exe")])
    assert bw.find_browser() is None


class _FakeProcess:
    def __init__(self, exit_code: int | None = None) -> None:
        self.exit_code = exit_code
        self.terminated = False

    def poll(self):
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True
        self.exit_code = 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.exit_code = -1


class _FakeSession:
    """每次拿 cookie 时按预设序列返回，模拟"登录前 / 登录后"。"""

    def __init__(self, batches: list[list[dict]]) -> None:
        self.batches = batches

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def all_cookies(self) -> list[dict]:
        batch = self.batches.pop(0) if len(self.batches) > 1 else self.batches[0]
        return batch


def _prepare(monkeypatch, tmp_path: Path, process: _FakeProcess) -> None:
    monkeypatch.setattr(bw, "find_browser", lambda: ("Chrome", tmp_path / "chrome.exe"))
    monkeypatch.setattr(bw.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(bw, "_http_json", lambda *a, **k: {"Browser": "Chrome/158"})
    monkeypatch.setattr(
        bw, "_open_page", lambda port, url: {"webSocketDebuggerUrl": "ws://fake"}
    )
    monkeypatch.setattr(bw.time, "sleep", lambda _seconds: None)


def test_capture_returns_cookies_once_logged_in(tmp_path, monkeypatch) -> None:
    process = _FakeProcess()
    _prepare(monkeypatch, tmp_path, process)

    session = _FakeSession(
        [
            [{"domain": ".zhihu.com", "name": "_xsrf", "value": "x"}],
            [{"domain": ".zhihu.com", "name": "z_c0", "value": "logged-in"}],
        ]
    )
    messages: list[str] = []

    result = bw.capture_cookies_via_window(
        profile_dir=tmp_path / "profile",
        timeout=10,
        status=messages.append,
        session_factory=lambda _url: session,
    )

    assert result is not None
    assert result.browser == "Chrome"
    assert result.cookies["z_c0"] == "logged-in"
    assert process.terminated, "拿到登录态后应关掉临时浏览器"
    assert any("登录" in message for message in messages)


def test_capture_stops_when_cancelled(tmp_path, monkeypatch) -> None:
    process = _FakeProcess()
    _prepare(monkeypatch, tmp_path, process)

    result = bw.capture_cookies_via_window(
        profile_dir=tmp_path / "profile",
        timeout=10,
        should_stop=lambda: True,
        session_factory=lambda _url: _FakeSession([[]]),
    )
    assert result is None
    assert process.terminated


def test_capture_returns_none_when_browser_closed(tmp_path, monkeypatch) -> None:
    process = _FakeProcess(exit_code=0)
    _prepare(monkeypatch, tmp_path, process)

    result = bw.capture_cookies_via_window(
        profile_dir=tmp_path / "profile",
        timeout=10,
        session_factory=lambda _url: _FakeSession([[]]),
    )
    assert result is None


def test_capture_without_browser_reports(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bw, "find_browser", lambda: None)
    messages: list[str] = []
    result = bw.capture_cookies_via_window(
        profile_dir=tmp_path / "profile", status=messages.append
    )
    assert result is None
    assert any("没找到" in message for message in messages)


class _FakeWs:
    """按 id 回包，并先插一个事件消息，验证客户端会跳过无关消息。"""

    def __init__(self, replies: dict[int, dict]) -> None:
        self.replies = replies
        self.sent: list[str] = []
        self.closed = False
        self._event_sent = False

    def send(self, raw: str) -> None:
        self.sent.append(raw)

    def recv(self) -> str:
        import json

        request = json.loads(self.sent[-1])
        if not self._event_sent:
            self._event_sent = True
            return json.dumps({"method": "Network.loadingFinished", "params": {}})
        reply = dict(self.replies[request["id"]])
        reply["id"] = request["id"]
        return json.dumps(reply)

    def close(self) -> None:
        self.closed = True


def test_cdp_session_skips_events_and_collects_cookies() -> None:
    import json

    ws = _FakeWs({1: {"result": {}}, 2: {"result": {"cookies": [{"name": "z_c0"}]}}})
    cdp = bw.CdpSession.__new__(bw.CdpSession)
    cdp._ws = ws
    cdp._next_id = 0

    cookies = cdp.all_cookies()
    assert cookies == [{"name": "z_c0"}]
    assert json.loads(ws.sent[0])["method"] == "Network.enable"


def test_cdp_session_raises_on_error() -> None:
    ws = _FakeWs({1: {"error": {"message": "boom"}}})
    cdp = bw.CdpSession.__new__(bw.CdpSession)
    cdp._ws = ws
    cdp._next_id = 0

    with pytest.raises(bw.CdpError):
        cdp.call("Network.enable")
