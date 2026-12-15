---
name: yunmo-control
description: Discover and control Yunmo (云墨) e-paper devices on a trusted LAN, including high-craft visual layouts, image/chart rendering, custom pages, home-page settings, standard/Qwen realtime voice configuration, and local Agent management. Use for device operation over local HTTP, not cloud/MQTT control.
license: MIT
metadata:
  version: 3.6.0
  author: Juno-cyber
  platforms: [linux, macos, windows]
  prerequisites:
    commands: [python3]
  tags: [yunmo, esp32, e-paper, voice-device, lan-control]
  hermes:
    tags: [yunmo, esp32, e-paper, voice-device, lan-control]
---

# 云墨 LAN 控制指南（Yunmo_x1 · 296×128）

在本 skill 目录下运行命令。核心脚本仅依赖 Python 3.10+ 标准库（Windows 用 `py -3 -X utf8` 替代 `python3`）。目标固件：**2.5.2.17**（向下兼容旧版可用 API）。

## 1. 快速启动（先发现，再操作）

操作设备前不要通读整个仓库、测试或全部文档；先执行发现命令，按需打开单个参考文档：

```bash
python3 scripts/check_update.py --timeout 8
python3 scripts/yunmo_discovery.py --json --save
```

- 更新检查异常/离线/本地有改动时会跳过，不得阻塞控屏。
- 若用户已提供 IP，跳过发现，直接运行 `python3 scripts/yunmo.py DEVICE_IP health`。
- 始终在面向用户的回复中称产品为 **云墨**（多设备用 `云墨（设备名/位置）`）；写操作前确认目标设备身份。

## 2. 任务路由（优先用脚本生成，不要手算坐标）

| 用户需求 | 首选命令 | 说明 |
|---|---|---|
| 查状态 / 诊断 / 列页面 / 看元素 / 切页 | `python3 scripts/yunmo.py IP health\|diagnostics\|pages\|elements N\|show N` | 先 `pages` 再决定写入哪一页；`diagnostics` 看内存与防残影刷新计数 |
| 排一页好看的待办 / 金句 / 时钟 / 看板 / 状态牌 / 简报 | `python3 scripts/compose_page.py --preset <name> ... --apply IP PAGE` | **首选**：零手算坐标、防重叠、自动清洗缺字 |
| 做高颜值圆角阴影卡片 / 2×2 指标网格 / AI 简报 / 折线图 / 热力图 / 混合时钟 | `python3 scripts/render_card.py --style <style> ... --apply IP PAGE` | 含 Bayer 网点底纹底图 + 原生清晰文字/实时时钟（支持 `clock-card/big-metric/sparkline/heatmap/poster-card/metric-grid/agent-brief`） |
| 上传照片 / 插画 / 海报 / 二维码，或程序创作复杂灰度画作 | `python3 scripts/img_to_epaper.py <file> --w 296 --h 128 --mode atkinson\|floyd\|bayer\|lineart\|crisp --upload IP --name <id>` | 默认自动对比度 + 清晰度锐化（`--sharpen 50`）：风景/插画选 `atkinson`、人像选 `floyd`、复古网点选 `bayer`、线稿选 `lineart`、二维码选 `crisp`；需图文混排时改 `--w 96 --h 96` 配 `compose_page.py --preset photo` |
| 仅修改已有页面的某一条文本 | `python3 scripts/yunmo.py IP call fridge.page.element.control --args-file args.json` | 用稳定 ID `action=update`，不清屏 |
| 自定义手写 `.layout` | `python3 scripts/quick_page_builder.py IP PAGE FILE --check --strict --sanitize` | 校验碰撞与缺字后再去掉 `--check` 推送；可加 `--preview out.png` |
| 常驻首页 / 语音配置 / 千问实时 / 本地 Agent | `python3 scripts/yunmo.py IP home\|voice\|voice-config\|agent` | 写语音配置前先检查 `health.audio_ready` |
| A2A 协作任务回传 / 查账本 | `python3 scripts/yunmo.py IP report --job ID --summary "..." [--mode silent\|chime\|speak] [--speak "..."] [--followup]` / `a2a-status` | 写入 2 小时跨唤醒上下文账本，并按分级静默/提示音/主动语音汇报（夜间 23:00-08:00 自动降级静默） |

> **美化与文案提炼铁律**：墨水屏不是聊天窗口。把用户长段描述压缩为「短标题（≤8字）+ 核心要点（≤2~3行）+ 简短脚注」，留白 ≥ 40%。详细示例与参数见 [视觉美化手册](references/visual-playbook.md)。

## 3. 常用速查命令

```bash
# 查看可用预设与卡片风格
python3 scripts/compose_page.py --list
python3 scripts/render_card.py --list

# 示例：一键生成并推送待办页（带备份）
python3 scripts/compose_page.py --preset todo \
  --title "今日重点" --items "完成联调,取快递,散步20分钟" --done 1 \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json

# 示例：高颜值阴影卡片 + 右侧原生 56px 实时时钟
python3 scripts/render_card.py --style clock-card \
  --name clock_bg --badge "YUNMO" --icon coffee \
  --title "晴 24C" --text "专注当下，记得喝水" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json

# 手写 .layout 时的标准流程（先离线校验 + 清洗缺字，再带备份推送）
python3 scripts/quick_page_builder.py DEVICE_IP PAGE_ID layout.layout --check --strict --sanitize --preview /tmp/preview.png
python3 scripts/quick_page_builder.py DEVICE_IP PAGE_ID layout.layout --sanitize --backup /tmp/before.json
```

## 4. 必须遵守的硬约束

- **先确认再写入**：写操作前确认目标设备与目标页；单设备请求严格串行。**写入超时绝不自动重试**，先回读状态确认是否已生效。
- **覆写前先备份**：替换整页前用 `--backup` 备份；遇不明确传输错误立即停止。
- **页面规则**：第 1 页是只读对话页；第 2–15 页为已有自定义页（`builtin:false`），默认第 2 页为“时间显示”。**务必先 `pages` 列出页面**，不要假设第 6 页存在，未经用户同意不要覆写第 2 页。
- **批量无闪烁刷新**：批量写元素全部 `refresh=false`，回读校验后用一次 `refresh_mode=auto` 呈现（小改动局刷、大窗口或切页自动全刷）。HTTP 200 不等于物理刷屏已完成。
- **动态时钟与字库安全**：实时时间/日期必须用原生 `dynamic=true dynamic_type=clock|date`（字体 12/14/16，`clock` 支持 56），严禁把实时时间画死在图片里；元素上限 30 个，内容落在 `x=5..291, y=2..126`；禁用 `·`、`・`、`—` 和 Emoji（统一用 ASCII `-` 或 `--sanitize`）。
- **无麦设备保护**：若 `health.audio_ready` 为 `false`（如无外置麦的 X1a），不要写入语音/全双工/实时语音配置。
- **仅限可信局域网**：设备 HTTP `:8080` 仅在可信 LAN/loopback 使用，严禁暴露公网。

## 5. 按需查阅（仅在需要细节时打开）

| 场景 | 参考文档 |
|---|---|
| 视觉美化、文案压缩与 Few-shot 范例 | [视觉美化手册](references/visual-playbook.md) |
| 预设模板与 `.layout` DSL 语法 | [模板与 DSL](references/page-templates.md) |
| HTTP/MCP 工具参数、位图格式、配网/改名 | [API 契约](references/api-reference.md) |
| 语音能力、全双工、千问实时与本地 Agent | [语音与 Agent](references/voice-and-agent.md) |
| 自定义页面、原生时钟与持久化 | [自定义页面](references/custom-pages.md) |
| 发现失败、双刷排查、写入恢复 | [故障排查](references/pitfalls.md) |
| 陪伴设计理念 / Hermes 定时自动化 | [设计哲学](references/display-philosophy.md) / [Hermes 工作流](references/hermes-workflow.md) |

除非用户明确要求，不要擅自创建定时任务（cron）。
