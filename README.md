# moyu-zhihu · 知乎终端客户端

在终端里刷知乎的小工具，平时摸鱼用。安装后命令是 `zht`，Python 包名是 `zhtui`。

## 安装

### 没装 Python：用 uv（推荐）

[uv](https://docs.astral.sh/uv/) 是一个单文件工具，会自动下载一个可用的 Python，
不需要你提前装 Python：

```bash
# Windows（PowerShell）
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

装好 uv 后：

```bash
uv tool install moyu-zhihu
zht
```

升级用 `uv tool upgrade moyu-zhihu`，卸载用 `uv tool uninstall moyu-zhihu`。

### 已有 Python 3.11+

```bash
pip install moyu-zhihu
zht
```

更推荐用 [pipx](https://pipx.pypa.io/)（隔离环境，不污染系统 Python）：

```bash
pipx install moyu-zhihu
zht
```

`zht --version` 看版本，`zht --help` 看启动参数。配置目录默认 `~/.config/zhtui`，
可以用 `--config-dir` 或环境变量 `ZHTUI_CONFIG_DIR` 覆盖。

## 功能

- 登录：专用浏览器窗口登录，或直接粘贴 Cookie（支持 curl / JSON）
- 热榜、推荐：分页浏览，右侧即时预览
- 问题详情、回答列表、评论（含子评论）阅读
- 专栏文章阅读（标题 / 作者 / 正文，↑/↓ 滚动、space 翻页、c 看评论、o 开浏览器）
- 设置：深色 / 浅色主题，图片模式（有图 / 无图）
- 老板键 `b`，一键伪装成编译日志
- 底栏快捷键可点击，`?` 查看完整快捷键说明

> 状态：**骨架 + 登录 + 热榜/推荐 + 阅读页 + 评论 + 设置已完成**，正在按
> [PLAN.md](https://github.com/Gazee0/moyu-zhihu/blob/main/PLAN.md) 逐块实现。

## 登录

首次启动进入登录页，两种方式（↑↓ 选择，Enter 确认）：

- **专用浏览器窗口登录（最稳，推荐）**
  启动一个使用独立 profile 的 Chrome / Edge / Chromium 窗口，你在里面正常登录知乎，
  程序通过浏览器自己的调试协议（CDP）直接取明文 cookie，登录成功后窗口自动关闭。
  这条路不读磁盘、不解密、不怕文件锁，Windows 和 macOS 都通用（Chrome 136+ 只允许在
  非默认 profile 上开调试，独立 profile 正好满足）。窗口内登录一次后 profile 会保留，
  之后选它通常秒进。
- **粘贴 Cookie**：浏览器 DevTools → Network → 任意请求 → 复制 `cookie:` 请求头，
  直接粘贴（也吃 Chrome 的「Copy as cURL」、JSON 导出）。`z_c0` 是 HttpOnly，
  `document.cookie` 里没有，要从请求头或 Application → Cookies 面板复制。

登录态存在配置目录的 `session.json`，下次启动自动进入首页。

## 开发

需要 Python 3.11+（推荐 3.12）。

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m zhtui        # 或安装后直接运行 zht
.venv/bin/pytest
```

发布到 PyPI 的步骤见
[RELEASING.md](https://github.com/Gazee0/moyu-zhihu/blob/main/RELEASING.md)。

## 目录

```
src/zhtui/
├── app.py        # App 外壳、帮助页、全局动作
├── api/          # 知乎接口封装与数据模型
├── ui/           # 首页、阅读页、评论页、文章页、设置页
├── auth/         # 浏览器窗口登录 / Cookie 解析
└── render/       # HTML、图片与终端图片协议
tests/            # 测试
PLAN.md           # 完整规划：接口实测结论、风险、分块与验收标准
```

## 说明

非官方客户端，数据来自知乎公开接口，仅供个人学习与交流。不存储、不转载内容；登录凭证只保存在本机。接口可能随时变更。
