"""老板键：一键切到「看起来在编译」的日志页，按任意键回来。"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static

# 假的构建日志：文件名挑常见的 C/C++ 结构，看过去就是一台机器在跑 make
SOURCES = [
    "src/core/engine.cpp",
    "src/core/config.cpp",
    "src/net/http_client.cpp",
    "src/net/socket.cpp",
    "src/net/dns_cache.cpp",
    "src/render/canvas.cpp",
    "src/render/texture.cpp",
    "src/render/shader.cpp",
    "src/audio/mixer.cpp",
    "src/audio/decoder.cpp",
    "src/scene/loader.cpp",
    "src/scene/graph.cpp",
    "src/scene/camera.cpp",
    "src/physics/collider.cpp",
    "src/physics/solver.cpp",
    "src/util/string.cpp",
    "src/util/timer.cpp",
    "src/util/thread_pool.cpp",
    "src/game/state.cpp",
    "src/game/input.cpp",
    "src/game/save.cpp",
    "src/ui/widget.cpp",
    "src/ui/layout.cpp",
    "src/ui/font.cpp",
    "third_party/imgui/imgui.cpp",
    "third_party/imgui/backends/imgui_gl3.cpp",
    "third_party/glm/glm.cpp",
]


def build_log() -> Text:
    """一行行拼出「make -j8」的输出，越往下百分比越高。"""
    lines = ["$ make -j8", "Scanning dependencies of target engine"]
    total = len(SOURCES)
    for index, source in enumerate(SOURCES, 1):
        percent = int(index / total * 100)
        lines.append(f"[{percent:3d}%] Building CXX object CMakeFiles/engine.dir/{source}.o")
        if index % 7 == 0:
            lines.append(f"[{percent:3d}%] Linking CXX shared library libengine.so")
    lines.append("[100%] Built target engine")
    lines.append("$ ")
    return Text("\n".join(lines))


class BossScreen(Screen):
    """掩护页：只显示一段假的构建日志。"""

    def compose(self) -> ComposeResult:
        yield Static(build_log(), id="boss-log")

    def on_key(self, event) -> None:
        """按任意键回到原来的界面（m 交给 App 的绑定处理，避免切换两次）。"""
        if event.key == "m":
            return
        event.stop()
        self.app.action_boss()
