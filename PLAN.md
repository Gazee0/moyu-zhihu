# 知乎 TUI（摸鱼版）实施规划

> 目标：在终端里刷知乎——浏览器/Cookie 登录、热榜/推荐、问题与回答、评论、主题/图片模式设置。
>
> 当前进度：**B0 骨架 ✅ · B1 登录（浏览器 / Cookie）✅ · B2 热榜+推荐 ✅ · B3 渲染器 ✅ · B5 阅读页 ✅ · B6 评论 ✅ · B7 设置 ✅**（老板键待做）
>
> 变更记录：B1 原先实现的是终端内扫码；知乎扫码接口在多数网络下直接返回 40352 风控，
> 已**整条移除**（模块、UI、测试、依赖），改为「读浏览器 Cookie + 粘贴 Cookie」两条路。
> 本规划基于对参考项目的源码阅读 + 对知乎线上接口的**实测验证**，不是纸面推演。

---

## 1. 范围

### 1.1 本期必做（v1）

| # | 能力 | 归属块 |
|---|---|---|
| 1 | 登录：从浏览器读 Cookie、粘贴 Cookie、登出（扫码已移除） | B1 |
| 2 | 推荐列表、热榜列表（分页、加载态、去重） | B2 / B4 |
| 3 | 问题详情、回答列表、正文阅读、评论列表（含子评论） | B2 / B5 / B6 |
| 4 | 设置：主题（深/浅）、图片模式（有图/无图） | B7 |
| — | 字号调节：**不做**（终端字体大小不可控，见第 12 章决策记录） | — |

### 1.2 顺手做（低成本高体验）

- 老板键 `m`：一键切编译日志（参考 zhihu-tui 的做法）
- 赞同 / 反对之外的最小互动：赞同回答
- 已读标记、阅读进度记忆
- 接口缓存（正文 30 分钟、图片永久），减少请求、降低风控触发
- 登录态失效（401）自动降级到登录页

### 1.3 明确不做（v1）

发回答/提问、私信、关注流、多账号、视频播放、站内搜索（v2 再加）、Sixel/Kitty 真图协议（v1 用半块字符近似）、字号调节（由终端控制，设置页仅保留一行说明）。

---

## 2. 参考项目结论

### 2.1 `starr-evan/zhihu-tui`（Python + Textual，MIT）

**可直接借鉴的**

- 整体骨架：`App` + `Screen` 栈式导航（`push_screen` / `pop_screen`），Home / Reader / Settings / About 分工清晰。
- **HTML → rich `Text` 渲染器**（`_Rich(HTMLParser)`）：处理段落、标题、列表、引用、表格、`<pre>`、公式 `span[data-tex]`、图片占位、视频占位、`link.zhihu.com` 外链还原，并用 rich 的 `Style(link=..., meta={"@click": ...})` 做可点击链接。这是全项目最值钱的代码，约 200 行，验证过能跑。
- 主题系统：注册多个 `textual.theme.Theme`，配置落 `~/.config/zhihu-tui/config.json`，设置页里实时预览、Esc 回滚。
- 线程模型：`@work(thread=True)` + `app.call_from_thread` 回主线程更新 UI，简单可靠。

**不足（正是我们要补的）**

- 登录是外挂 CLI（`zhihu login --qrcode` 生成 PNG），TUI 内无登录界面 → 我们做**内嵌扫码页**。
- 无字号、无图片渲染（图片只是一行链接）。
- `get_question` 已失效（见 3.2），问题详情拿不到描述。
- 列表/阅读靠 `ListView` + `Static`，长文滚动性能一般；无缓存层。

### 2.2 `zhihulite/hydrogen`（Android，Lua/LuaJVM，MIT）

**结论：架构不可复用，但有两个 API 层面的重要情报。**

- 它是 WebView 登录（加载 `zhihu.com/signin`，抓 Cookie），**没有二维码登录**，不能满足需求 1。
- 它维护了一套 `zse96` 签名（326 行 Lua，类 SM4 + base64），给 `www.zhihu.com` 的请求补 `x-zse-96` 头。
- 它用 App 端接口（`api.zhihu.com` + `x-app-za` / `x-app-bundleid` / Bearer token），与网页 Cookie 体系不同。

**对本项目的意义**：zse96 是"接口被拒"时的最后底牌，但**本次实测表明当前 403 不是签名问题**（见第 4 章），所以 v1 不移植 zse96，只作为已知备选记录在案。hydrogen 的接口清单（如 `comment_v5`、`feed-root`）可作为 v2 扩展参考。

---

## 3. 接口实测结果（关键产出）

> 测试环境：本机，复用 `~/.zhihu-cli/cookies.json` 的有效登录态（`z_c0` / `_xsrf` / `d_c0`）。
> 结论：**纯 Cookie + 浏览器头即可访问，无需 zse96 签名**。

### 3.1 可用接口（全部已实测 200）

| 用途 | 方法 | 路径 | 关键参数 |
|---|---|---|---|
| 当前用户 | GET | `/api/v4/me` | — |
| 热榜 | GET | `/api/v4/creators/rank/hot` | `domain=0&limit=50` |
| 推荐流 | GET | `/api/v3/feed/topstory/recommend` | `limit=N&action=down`（翻页用返回的 `paging.next`） |
| 回答列表 + 问题详情 | GET | `/api/v4/questions/{qid}/answers` | `offset&limit&sort_by=default|updated`，见下方 include |
| 单回答正文 | GET | `/api/v4/answers/{aid}` | `include=content,voteup_count,comment_count,author,question` |
| 一级评论 | GET | `/api/v4/answers/{aid}/comments` | `limit&offset` |
| 子评论 | GET | `/api/v4/comments/{cid}/child_comments` | `limit&offset`（另有 `comment_v5/.../child_comment` 可用，含 `counts.total_counts`） |
| 赞同回答 | POST | `/api/v4/answers/{aid}/voters` | 需 `x-xsrftoken` |
| 创建二维码 | POST | `/api/v3/account/api/login/qrcode` | body `{}` → `{token, link, expires_at}` |
| 轮询扫码 | GET | `/api/v3/account/api/login/qrcode/{token}/scan_info` | 受风控，见第 4 章 |

### 3.2 一个重要的坑与解法

`GET /api/v4/questions/{qid}` 现在返回 **403 `请求参数异常`（code 10003）**，网页 HTML `zhihu.com/question/{id}` 也被 `zse-ck` JS 挑战拦住（403）。

**解法（已验证）**：问题描述从回答列表接口的嵌套字段取：

```
/api/v4/questions/{qid}/answers
  ?include=data[*].content,voteup_count,comment_count,created_time,updated_time,author,
           question.detail,question.title,question.answer_count,question.follower_count
```

返回的 `data[0].question` 中带 `title`、`detail`（完整 HTML 描述）、`answer_count`、`follower_count` 等 —— **一次请求同时拿到问题详情和回答列表**，还省了一次请求。

### 3.3 数据结构要点

- 热榜：`data[].question{id,title}`、`data[].detail_text`（热度文案）、`data[].reaction.new_pv`
- 推荐：`data[].target{type: answer|article, id, question{title}, author{name}, voteup_count, excerpt,...}`
  **注意**：推荐流不带完整正文，进阅读页时按 `answer.id` 调 `/api/v4/answers/{aid}` 补齐。
- 回答：`content` 是知乎富文本 HTML（`<figure>` 图片、`<span data-tex>` 公式、`<a href="https://link.zhihu.com/?target=...">` 外链）
- 评论：`content`、`vote_count`（不是 `like_count`）、`author.member.name`、`created_time`

---

## 4. 最大风险：二维码轮询被风控

### 4.1 现象（实测）

- 创建二维码 **成功**：`200`，返回 `token` / `link`（形如 `https://www.zhihu.com/account/scan/login/<base64>?/api/login/qrcode`），`expires_at` 为 1 小时。
- 轮询 `scan_info` **失败**：

```json
{"error":{"need_login":true,
 "redirect":"https://www.zhihu.com/account/unhuman?type=S6E3V1&need_login=true&session=...&from=anticrawl",
 "code":40352,
 "message":"系统监测到您的网络环境存在异常，为保证您的正常访问，请点击下方验证按钮进行验证。"}}
```

### 4.2 定性

试过 5 种组合，**全部 40352**：

| 尝试 | 结果 |
|---|---|
| 纯 `requests` + 浏览器头 | 40352 |
| 补 `x-zse-93: 101_3_3.0` | 40352 |
| 伪装 App 头（`x-app-za` 等） | 40352 |
| `curl_cffi` 模拟 Chrome TLS/JA3 指纹 | 40352 |
| POST 代替 GET | 405（方法不对，说明端点本身没错） |

即：**不是签名问题，也不是 TLS 指纹问题，是知乎对该网络环境 / 该行为的「反爬人机验证」**（`from=anticrawl`）。验证页需要滑动/点选，终端内无法完成；且验证 session 与我们 HTTP 会话不是同一个，浏览器里通过后也带不回来。

### 4.3 对策（三层，全部纳入设计）

1. **默认路径**：正常实现扫码登录。轮询一旦拿到 `40352`，登录页立即切换成明确的提示，而不是傻等一下午（当前 pyzhihu-cli 会静默重试到超时，体验很差）。
2. **一键兜底 A —— 复用已有登录态**：启动时优先读 `~/.zhihu-cli/cookies.json`（你机器上这份是有效的，实测可用），直接进首页。这条保证「今天就能摸鱼」。
3. **一键兜底 B —— 粘贴 Cookie 登录**：登录页给一个输入框，粘贴浏览器 Cookie 字符串（`z_c0=...; _xsrf=...`），校验 `/api/v4/me` 通过即保存。这是所有同类工具最可靠的登录方式。

> 结论：扫码登录按需求做，但**不把它当作唯一入口**。风险透明化，不让功能变成死胡同。
> 备注：40352 有可能是临时性/网络相关的封禁（本机今天早上的登录是成功的）。实现后可在别的网络再试；如果恢复，扫码就是丝滑路径。

---

## 5. 技术选型

| 项 | 选择 | 理由 |
|---|---|---|
| 语言 | Python 3.12 | 参考项目同栈，渲染器/主题可借鉴；迭代最快 |
| TUI 框架 | Textual ≥ 0.80（实测本机 8.2.8） | CSS 布局、焦点/键盘、主题、`@work` 线程模型完善；参考项目验证过 |
| HTTP | `requests`（可选 `curl_cffi`） | 简单够用；`curl_cffi` 作为可选依赖应对指纹场景 |
| 二维码 | `qrcode` + 半块字符（`▀▄█`） | 纯文本渲染，无需图片协议，实测 43 列 × 22 行，可扫 |
| 图片（有图模式） | `Pillow` 缩放 + 彩色半块字符 | 任何终端都能显示，走 ANSI truecolor；磁盘缓存 |
| 工程 | `uv` + `venv` + `pyproject.toml`，入口 `zh` | 启动快、依赖干净 |

> 选 Python 而非 Go/Rust 的核心理由：**HTML→终端富文本渲染器是这类工具的核心复杂度**，参考项目已有一份验证过的 Python 实现；Go/Rust 要重写全部渲染逻辑，v1 周期至少翻倍。

---

## 6. 目录结构

```
zhihu-tui/
├── pyproject.toml
├── README.md
├── PLAN.md
├── .python-version            # 3.12
├── src/zhtui/
│   ├── __main__.py            # python -m zhtui
│   ├── app.py                 # Textual App：全局绑定、Screen 注册、主题加载
│   ├── config.py              # 配置读写（原子写）+ 默认值 + 版本迁移
│   ├── session.py             # Cookie 读写、导入 ~/.zhihu-cli、校验登录态
│   ├── api/
│   │   ├── client.py          # Session 封装：限速、重试、错误分类、401/40352 信号
│   │   ├── endpoints.py       # 业务方法：hot / feed / answers / comments / vote
│   │   └── models.py          # dataclass：Question / Answer / Comment / FeedItem / Author
│   ├── auth/
│   │   ├── browser_cookies.py # 浏览器 Cookie 读取（Firefox/Chrome 解密）+ 粘贴解析
│   │   └── cookie_input.py    # 粘贴 Cookie 解析与校验
│   ├── render/
│   │   ├── html.py            # HTML → rich Text（移植并改造参考实现）
│   │   └── images.py          # 图片下载 / 缩放 / 半块渲染 / 缓存
│   ├── ui/
│   │   ├── login.py           # 登录页（浏览器读取 / Cookie 粘贴）
│   │   ├── home.py            # 双栏：列表 + 预览
│   │   ├── reader.py          # 问题 + 回答阅读
│   │   ├── comments.py        # 评论（一级 + 子评论）
│   │   ├── settings.py        # 设置弹层
│   │   ├── boss.py            # 老板键
│   │   └── widgets.py         # 通用组件（状态栏、键位提示、加载态）
│   └── theme.py               # 深色/浅色/高对比主题定义
└── tests/
    ├── test_html_render.py    # 固定 HTML 样本 → 断言输出文本/样式
    ├── test_models.py         # 接口 JSON → dataclass
    └── fixtures/*.json        # 录制的真实响应（脱敏）
```

---

## 7. 界面与交互

### 7.1 主界面（双栏，摸鱼主战场）

```
┌ 知乎 · 摸鱼 ───────────────────────── 明夕何夕 ─────┐
│ 1 热榜   2 推荐                              s 设置  │
├────────────────────────┬────────────────────────────┤
│ 1 如何看待美国陆军… 5.8万│ ▍如何看待美国陆军在爱荷华州… │
│ 2 为什么现在年轻人…  3.2万│ ──────────────────────────  │
│ 3 你见过最离谱的…     1.9万│ 作者 XXX  ▲1.2k  评论 99    │
│ …                       │                            │
│ 已加载 20/∞  (r 刷新)   │ 回答正文渲染区（可滚动）     │
├────────────────────────┴────────────────────────────┤
│ j/k 移动 · Enter 阅读 · c 评论 · v 赞同 · m 老板键    │
└──────────────────────────────────────────────────────┘
```

左侧选中条目 → 右侧即时预览（不切屏就能看个大概），`Enter` 进全屏阅读。

### 7.2 阅读页

```
┌ 问题 ──────────────────────────────────── 3/128 回答 ┐
│ 问题标题（粗体，可换行）                              │
│ 回答 128 · 关注 1.2万 · 被浏览 58万   [a] 展开问题描述 │
├───────────────────────────────────────────────────────┤
│ 作者 · ▲1.2k · 评论 99 · 发布于 2024-11-27            │
│                                                       │
│ 正文（HTML 渲染：标题/引用/列表/公式/代码/图片占位）   │
├───────────────────────────────────────────────────────┤
│ n/p 切回答 · j/k 滚 · 空格翻页 · c 评论 · v 赞同 · o 打开│
└───────────────────────────────────────────────────────┘
```

### 7.3 评论页

一级评论 + 内嵌子评论（默认折叠，`Enter` 展开），显示 `作者 · 赞数 · 时间`，`r` 刷新、`m` 加载更多。

### 7.4 设置弹层

```
设置
  主题      深色 / 浅色 / 高对比        ← 实时预览，Esc 回滚
  图片      无图 / 缩略图
  每页条数  10 / 20 / 30
  清除缓存
  退出登录
  关于
  ──────────────────────────
  提示：终端字号请用 Cmd/Ctrl +/- 调整
```

### 7.5 快捷键总表

| 场景 | 按键 |
|---|---|
| 全局 | `1` 热榜 `2` 推荐 `s` 设置 `m` 老板键 `?` 帮助 `q` 退出 `Esc` 返回 |
| 列表 | `j/k` `↑/↓` 移动，`Enter` 阅读，`c` 看评论，`r` 刷新，`g/G` 顶/底，`/` 搜索（v2） |
| 阅读 | `j/k` 滚动，`空格/b` 翻页，`n/p` 下一篇/上一篇，`a` 问题详情，`c` 评论，`v` 赞同，`o` 浏览器打开 |
| 评论 | `j/k` 移动，`Enter` 展开子评论，`m` 加载更多，`r` 刷新 |

---

## 8. 数据与状态

```python
@dataclass(slots=True)
class Author:   name: str; url_token: str = ""; headline: str = ""
@dataclass(slots=True)
class Question: id: str; title: str; detail_html: str = ""
                answer_count: int = 0; follower_count: int = 0; visit_count: int = 0
@dataclass(slots=True)
class Answer:   id: str; qid: str; question_title: str; author: Author
                content_html: str; votes: int; comments: int; created: int; updated: int
@dataclass(slots=True)
class Comment:  id: str; author: str; content_html: str; votes: int; created: int
                children: list["Comment"]; child_count: int
@dataclass(slots=True)
class FeedItem: kind: str; id: str; qid: str | None; title: str
                author: Author; votes: int; excerpt: str
```

- 配置：`~/.config/zhihu-tui/config.json`（theme / image_mode / page_size / read_marks）
- 会话：`~/.config/zhihu-tui/session.json`（`0600`），首次启动可从 `~/.zhihu-cli/cookies.json` 导入
- 缓存：`~/.cache/zhihu-tui/`，正文 JSON 30 分钟 TTL，图片永久（带 LRU 上限 200MB）

---

## 9. 分块实施计划

> 原则：**每块独立可运行、可验收**，跑通再开下一块。B0–B2 完成后就有终端里能看的内容，之后是体验叠加。

### B0 · 项目骨架（0.5 天）

- `git init`、`uv` 建 venv（Python 3.12）、`pyproject.toml`（`textual`、`requests`、`qrcode`、`pillow`）
- 入口 `zh` / `python -m zhtui`，一个能跑起来的空 App（含 CSS、状态栏、Footer）
- `config.py`：读写、默认值、原子写、坏文件不崩
- 测试脚手架（pytest）+ `scripts/smoke.py`（无 TUI 的接口冒烟）

**验收**：`uv run zh` 出现空壳界面，`q` 退出；`uv run pytest` 绿。

### B1 · 登录（1.5 天）★需求 1

- `session.py`：Cookie 存取、导入 `~/.zhihu-cli`、`GET /api/v4/me` 校验
- `auth/qrcode_flow.py`：`POST /login/qrcode` → 拿 `token/link` → 轮询 `scan_info` 状态机（未扫 / 已扫待确认 / 成功 / 过期 / `40352` 风控）
- `auth/qr_render.py`：矩阵 → 半块字符，带静区，支持终端窄时降级为链接
- `ui/login.py`：登录页（`b` 从浏览器读取、`c` 粘贴 Cookie；扫码链路已移除）
- 401 全局兜底：任何页面遇到登录失效 → 弹登录页

**验收**：无登录态首启 → 登录页 → 能生成并展示二维码 → 轮询有状态文案 → 风控时给出明确提示与 Cookie 兜底入口；粘贴 Cookie 能登录成功；登出后回到登录页。

### B2 · API 客户端（1 天）★需求 2、3（数据层）

- `api/client.py`：单 Session + 锁、最小请求间隔 150ms、超时 15s、5xx 退避重试 2 次、错误分类（`AuthError` / `RiskBlocked` / `ApiError`）
- `api/endpoints.py`：`hot()`、`recommend(after_id)`、`question_with_answers(qid, offset, sort)`、`answer(aid)`、`comments(aid, offset)`、`child_comments(cid, offset)`、`vote(aid)`
- `api/models.py`：JSON → dataclass，容错（字段缺失给默认值）
- 正文缓存（30 分钟）

**验收**：`scripts/smoke.py` 依次拉热榜/推荐/回答/评论并打印摘要，全部 200 且数据非空；断网时报错文案友好。

### B3 · 渲染管道（1.5 天）★需求 4（阅读体验底座）

- `render/html.py`：移植参考实现的 `TV` 解析器并增强：图片占位（根据图片模式输出不同内容）、公式、代码块、引用、表格、有序/无序列表、链接可点击
- `render/images.py`：下载 → Pillow 缩放至阅读区 70% 列宽（2 字符 ≈ 1 像素列）→ 彩色半块渲染 → 缓存；无图模式直接跳过下载
- 不提供字号档位（决策见第 12 章），正文排版使用固定的行距与左右边距

**验收**：录制 3 篇不同结构回答做 fixture 测试，输出文本与样式断言；有图/无图两种模式都能稳定渲染不报错；长文（2 万字）渲染 < 300ms。

### B4 · 主界面列表（1.5 天）★需求 2

- `ui/home.py`：双栏布局（`Horizontal` + `ListView` + 预览 `VerticalScroll`）
- Tab 切换（`1/2`）、列表分页（滚到底自动加载）、去重（按 id）、刷新（`r`）、加载骨架/错误态
- 选中即时预览（防抖 150ms，避免快速移动时狂发请求）
- 已读标记（配置里存 id 集合，选中后显示 `·`）

**验收**：热榜与推荐都能翻页到 100+ 条不卡；快速 `j` 不会请求风暴；断网时列表区显示可重试的错误态。

### B5 · 阅读页（1.5 天）★需求 3、4

- `ui/reader.py`：问题头（标题/关注数/浏览数/`a` 展开描述）+ 当前回答正文
- `n/p` 切换回答（含懒加载下一批）、`j/k`/`空格` 滚动、`g/G`
- `v` 赞同（乐观更新 + 失败回滚）、`o` 浏览器打开
- 阅读进度记忆（按 question id 记住最后看到第几个回答、滚动位置）

**验收**：从热榜任一问题进入，能连续翻 10+ 个回答不重复不越界；长文滚动流畅（>5000 行文本不掉帧）；赞同成功后票数 +1。

### B6 · 评论页（1 天）★需求 3

- `ui/comments.py`：一级评论列表、子评论折叠展开、加载更多、空态
- 评论正文也走 HTML 渲染器（评论里也有富文本/图片）
- 子评论接口：`/api/v4/comments/{cid}/child_comments`

**验收**：任意热榜回答能看到评论，含子评论的能展开；加载更多不重复。

### B7 · 设置（1 天）★需求 5

- `ui/settings.py`：主题（深/浅/高对比）、图片模式两档、每页条数、清缓存、登出、关于
- 即时生效 + 持久化；切换主题时全文重渲染
- `theme.py`：两套（+高对比）配色，确保深色下代码块/引用/链接对比度达标

**验收**：改任一项设置立即生效并跨重启保留；深/浅两套截图肉眼检查对比度；Ctrl+C 后配置不丢。

### B8 · 打磨与交付（1 天）

- 老板键 `m`（假的 `make -j8` 编译日志，再按任意键返回原界面）
- 帮助页 `?`（快捷键 + 免责声明 + 参考项目致谢）
- 全局错误提示条（统一 `notify`）、首次启动引导
- README（安装/使用/截图/免责声明）、`uv build` 产物可 `uvx` 运行
- 性能收尾：列表 500 项不卡、内存 < 150MB

**验收**：全新机器按 README 三步能跑通；`q` 退出无残留线程。

---

## 10. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| **扫码轮询 40352 风控**（已实测） | 扫码登录不可用 | 已移除扫码，改为读浏览器 Cookie / 粘贴 Cookie |
| 登录态过期（401） | 全部页面失效 | 全局拦截 → 跳登录页；Cookie 导入一分钟搞定 |
| 知乎接口变更（历史上很常见） | 某功能突然 404/403 | 接口集中在 `endpoints.py`；每个接口有 fixture 测试；错误可区分"参数变了" |
| `/api/v4/questions/{id}` 已失效 | 问题详情缺失 | 已用 `answers` 的嵌套 `question.detail` 绕过（已验证） |
| 请求过频触发限流 | 加载失败 | 全局 150ms 间隔 + 退避重试 + 缓存 |
| 长文渲染卡顿 | 摸鱼体验差 | 只在可见区域渲染；正文按块懒渲染；实测 >300ms 则优化 |
| 终端不支持真彩色 / 宽度不足 | 图片/二维码观感差 | 检测 `COLORTERM` 降级为 256 色；二维码窄屏降级为链接 |
| 免责与合规 | — | 首次启动与帮助页展示免责声明（非官方接口、仅供个人学习） |

---

## 11. 里程碑

| 里程碑 | 包含 | 产出 |
|---|---|---|
| **M1 能登录能拉数据** | B0 + B1 + B2 | 浏览器/Cookie 登录成功，smoke 脚本全绿 |
| **M2 能摸鱼了** | B3 + B4 | 热榜/推荐 + 右侧预览，可滚可翻页 |
| **M3 能读能聊** | B5 + B6 | 全屏阅读、切回答、看评论 |
| **M4 能调能发** | B7 + B8 | 设置全生效、老板键、README、可分发 |

预计总工时 **约 8.5 天**（单人）；M2 结束即可日常使用。

---

## 12. 决策记录（已确认）

| 决策 | 结论 | 说明 |
|---|---|---|
| 技术栈 | **Python + Textual** | 复用已验证的 HTML→rich 渲染器；Go/Node 需全部重写，周期翻倍 |
| 字号 | **不做** | 终端字体大小由模拟器控制，TUI 无法真正改变。设置页仅保留一行提示：用终端快捷键调字号 |
| 命令名 | **`zht`** | 与本地已有的 `zh`（zhihu-tui）区分 |
| 二维码渲染 | **背景色格子，不用半块字符** | 见下方"实测踩坑" |
| 有图模式 | **终端内彩色半块缩略图** | 下载后用 Pillow 缩放，`▀▄█` + ANSI truecolor 渲染，带磁盘缓存；无图模式跳过下载 |

### 实测踩坑：半块字符画二维码扫不出来

第一版用 `▀`（上半块）+ 前景/背景色画二维码，视觉上很像，但手机扫不出来。排查过程：

1. 从用户截图裁剪二维码区域，zxing / OpenCV 全部解码失败；
2. 把同样的点阵按"每模块 8×16 像素"重建成图片再解码 —— **成功**，说明点阵数据本身没问题；
3. 结论：问题在终端对 `▀` 的渲染。浏览器类终端（xterm.js）受字体行高影响，
   字形往往占不满"半个字符高度"，模块边界错位 1–2 像素，二维码就废了；
4. 换成 **每个模块 = 一个空格 + 背景色**：空格没有字形，整格就是背景色，边界永远精确。

配套做了两件事：

- `fit()` 自适应：优先"每模块 2 字符宽"（模块接近正方形，最好扫）；宽屏不够时退到
  "每模块 1 字符宽"（垂直 2:1 拉伸）。实测 zxing 能正确解码 2:1 拉伸的二维码。
- 回归测试 `tests/test_login_qr_scan.py`：让 Textual 导出登录页 SVG，把色块重建成位图，
  再用 zxing 解码，断言解出的正是二维码链接。以后谁改渲染都得过这一关。

### 由此带来的影响

- 需求 5 收敛为两项：**主题（深/浅/高对比）+ 图片模式（有图/无图）**，另附每页条数、清缓存、登出。
- `B7` 工时从 1.5 天降到 1 天，总工期 9 天 → 8.5 天。
- 渲染层不引入缩放概念，图片宽度固定为阅读区 70% 列宽，避免"设置改了但看不出变化"的迷惑。

---

## 附：验证记录

本规划中的接口结论均为**本机实测**（时间：2026-11-27 11:2x，复用有效登录态）。已确认可用的接口见第 3.1 节表格；已确认失效/受限的见 3.2 与第 4 章。风控码 `40352` 的完整响应已记录在第 4.1 节，实现 B1 时据此做状态机分支。

## 附：参考实现位置

- 二维码终端渲染：`zhihu_cli/auth.py::_render_qr_half_blocks`
- 扫码流程：`zhihu_cli/auth.py::_qrcode_login_api`
- HTML 渲染器：`zhihu_tui/app.py::_Rich`
- 主题系统：`zhihu_tui/themes.py`
- zse96 签名（备选底牌）：`hydrogen/app/src/main/assets/services/api/zse96.lua`
