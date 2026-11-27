# moyu-zhihu · 知乎终端客户端

> 命令仍然叫 `zht`，Python 包名仍然是 `zhtui`。

在终端里刷知乎的小工具，平时摸鱼用。

> 状态：**骨架 + 登录 + 热榜/推荐 + 阅读页 + 评论 + 设置已完成**，正在按 [PLAN.md](PLAN.md) 逐块实现。
> 现在可以刷推荐和热榜（卡片流 / 预览），回车进阅读页看问题与回答，空格展开全文，`c` 看评论。

## 计划中的能力

- 登录：从本机浏览器读取知乎 Cookie（Chrome / Firefox），或直接粘贴 Cookie（支持 curl / JSON）
- 热榜、推荐：分页浏览，右侧即时预览
- 问题详情、回答列表、评论（含子评论）阅读
- 设置：深色 / 浅色主题，图片模式（有图 / 无图）
- 老板键 `m`，一键伪装成编译日志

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
