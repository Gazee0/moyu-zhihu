# moyu-zhihu · 知乎终端客户端

> 命令仍然叫 `zht`，Python 包名仍然是 `zhtui`。

在终端里刷知乎的小工具，平时摸鱼用。

> 状态：**骨架 + 登录 + 热榜/推荐 + 阅读页 + 评论 + 设置已完成**，正在按 [PLAN.md](PLAN.md) 逐块实现。
> 现在可以刷推荐和热榜（卡片流 / 预览），回车进阅读页看问题与回答，空格展开全文，`c` 看评论。

## 计划中的能力

- 登录：从本机浏览器读取知乎 Cookie，或直接粘贴 Cookie（支持 curl / JSON）
- 热榜、推荐：分页浏览，右侧即时预览
- 问题详情、回答列表、评论（含子评论）阅读
- 专栏文章阅读（标题 / 作者 / 正文，↑/↓ 滚动、space 翻页、c 看评论、o 开浏览器）
- 设置：深色 / 浅色主题，图片模式（有图 / 无图）
- 老板键 `m`，一键伪装成编译日志

## 登录

首次启动进入登录页，三种方式（↑↓ 选择，Enter 确认）：

- **专用浏览器窗口登录（最稳，推荐）**
  启动一个使用独立 profile 的 Chrome / Edge / Chromium 窗口，你在里面正常登录知乎，
  程序通过浏览器自己的调试协议（CDP）直接取明文 cookie，登录成功后窗口自动关闭。
  这条路不读磁盘、不解密、不怕文件锁，Windows 和 macOS 都通用（Chrome 136+ 只允许在
  非默认 profile 上开调试，独立 profile 正好满足）。窗口内登录一次后 profile 会保留，
  之后选它通常秒进。
- **从本机浏览器读取**
  - Firefox 系：Firefox / Zen / LibreWolf —— `cookies.sqlite` 是明文，直接读
  - Chromium 系：Chrome / Edge / Brave / Vivaldi / Chromium / Opera / Arc —— 解密 `Cookies` 库，
    Windows 走 DPAPI + AES-256-GCM，macOS 走钥匙串 + AES-128-CBC，Linux 走 `peanuts` + AES-128-CBC
  - 两个已知限制：浏览器运行时独占 `Cookies` 库（关掉浏览器再选它）；
    Chrome ≥ 127 在 Windows 上会使用 v20 App-Bound 加密，属于浏览器官方防导出机制，
    离线**解不开** —— 这种情况会明确提示，改用「窗口登录」或「粘贴 Cookie」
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

配置目录默认 `~/.config/zhtui`，可用 `--config-dir` 或环境变量 `ZHTUI_CONFIG_DIR` 覆盖。

## 目录

```
src/zhtui/
├── app.py        # App 外壳、主屏、帮助页
├── config.py     # 配置读写（原子写、坏数据回退）
└── theme.py      # 深色 / 浅色主题
tests/            # 配置与外壳冒烟测试
PLAN.md           # 完整规划：接口实测结论、风险、分块与验收标准
```

## 说明

非官方客户端，数据来自知乎公开接口，仅供个人学习与交流。不存储、不转载内容；登录凭证只保存在本机。接口可能随时变更。
