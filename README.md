# 云墨 E-Paper Skill

让 Agent 通过局域网操控云墨墨水屏设备。支持画布、自定义页面、时钟、图片、标准语音/千问实时语音、设备名称、常驻页与本地 Agent 管理。

安装后，Agent 在对话、状态报告和页面文案中统一将产品称为“云墨”；多设备使用“云墨（设备名/位置）”区分。Skill 不会未经用户要求改写设备中保存的名称。

**Agent 从 [SKILL.md](SKILL.md) 开始，不需要通读仓库。** 当前适配 `Yunmo_x1` 固件 **2.5.2.12**，旧版按设备实际提供的接口使用。开机有麦克风显示“云墨x1a - Litsea”，无麦克风显示“云墨x1 - Litsea”。对话页 1 只读，已创建的 2–15 页均为自定义页，默认第 2 页为“时间显示”。

## 快速使用

核心只需要 Python 3.10+，无需安装 Python 依赖。以下命令从仓库根目录执行；Windows 使用 `py -3 -X utf8` 替代 `python3`，布局和参数保存成 UTF-8 文件，避免不同 Shell 的引号差异。

每次开始使用前执行一次限时更新检查。它先查询远程提交号，只有发现更新才下载 Git 数据；只会快进干净的 `main` 分支，超时则继续使用当前版本。

```bash
python3 scripts/check_update.py --timeout 8
```

```bash
python3 scripts/yunmo_discovery.py --json --save
python3 scripts/yunmo.py DEVICE_IP health
python3 scripts/yunmo.py DEVICE_IP pages
python3 scripts/yunmo.py DEVICE_IP elements 2
```

将 `DEVICE_IP` 替换为发现结果中选定的地址。整页显示：

```bash
python3 scripts/quick_page_builder.py DEVICE_IP PAGE_ID templates/hello.layout --check
python3 scripts/quick_page_builder.py DEVICE_IP PAGE_ID templates/hello.layout --backup before.json
```

第一条仅离线校验；第二条会替换画布页内容、校验回读结果，再请求一次显示。`before.json` 保存修改前的元素，可用于恢复。`PAGE_ID` 填页面列表中用户指定可替换的页，或调用 `fridge.page.control action:create` 后返回的页码。不要假设第 6 页始终存在，也不要擅自清空默认时间页。

语音 URL 查询与修改（保存后重启生效，脚本不会自动重启，也不改变 OTA 地址）：

```bash
python3 scripts/yunmo.py DEVICE_IP voice
python3 scripts/yunmo.py DEVICE_IP voice --url wss://your-voice-server.example/ws
python3 scripts/yunmo.py DEVICE_IP voice-config
```

`health` 会报告麦克风和音频是否就绪，音频不可用时仍可编辑画布。小智全双工和端到端
实时语音均通过带 `revision` 的配置文件设置，API Key 不会回读。本地 Agent 状态可用
`python3 scripts/yunmo.py DEVICE_IP agent` 查询。写入示例和任务、记忆边界见
[语音与 Agent](references/voice-and-agent.md)。

其他常用操作：

```bash
python3 scripts/yunmo.py DEVICE_IP show 5
python3 scripts/yunmo.py DEVICE_IP home
python3 scripts/yunmo.py DEVICE_IP home --page 2 --timeout-min 2
python3 scripts/yunmo.py DEVICE_IP name --set "书桌云墨"
```

`timeout-min 0` 关闭自动返回；设置常驻页本身不会切页。完整参数见 [API](references/api-reference.md)。

## 安装到 Agent

仓库是维护来源，安装副本由脚本同步；不自动提交、推送或创建定时任务。

```bash
python3 scripts/install_skill.py --agent hermes --dry-run
python3 scripts/install_skill.py --agent hermes
python3 scripts/install_skill.py --agent codex
python3 scripts/install_skill.py --agent dsh --with-a2a --pair
python3 scripts/install_skill.py --target /path/to/your-agent/skills/yunmo-control
```

默认分别安装到 `~/.hermes/skills/smart-home/yunmo-control`、`$CODEX_HOME/skills/yunmo-control`（未设置时为 `~/.codex/skills/yunmo-control`）和 `$DSH_HOME/skills/yunmo-control`（未设置时为 `~/.dsh/skills/yunmo-control`）。`--target` 或 `YUNMO_SKILL_DIR` 可指定其他运行环境。安装会清理受管理目录里的过期同类文件，拒绝符号链接与危险路径。

### DeepSeek Harness (DSH) 免配置 A2A 协同（云墨语音直驱电脑算力）

执行 `--agent dsh --with-a2a` 会把 `a2a/` 包装为 DSH 原生插件包 `dsh-yunmo-a2a` 安装到 `$DSH_HOME/profiles/web/`，并生成 `0600` 权限的 `$DSH_HOME/yunmo-a2a.json`（默认开启局域网自动发现 + WebSocket 反向直连、保留 10 次/分钟限流、默认复用历史会话、仅新建会话时设 `workspace-write` 初始权限且不覆盖会话中手动调整的权限等级）：

```bash
# 一键安装 Skill + 注册 DSH 原生插件（开启 DSH 后自动发现并直连局域网云墨，无需手动填 IP/Token）
./deploy.sh --agent dsh --with-a2a

# 查看注册、直连云墨状态 / 命令行启停 / 卸载注册
python3 scripts/install_skill.py --agent dsh --a2a-status
python3 scripts/install_skill.py --agent dsh --disable-a2a
python3 scripts/install_skill.py --agent dsh --enable-a2a
python3 scripts/install_skill.py --agent dsh --uninstall-a2a
```

安装完成后，平时直接正常启动 DSH（桌面端或 `dsh web`）即可自动发现局域网内的云墨并主动建立 `ws://<云墨IP>:8080/ws/agent` 长连接（无需在电脑放行入站端口，也不需要在云墨 `/ui` 手动填写电脑 IP 和 Token；电脑换 IP 或云墨重置后均自动重连）。在 DSH「插件」页面里点关闭 **`dsh-yunmo-a2a`** 开关会立即断开长连接并释放 `:3081` 端口，点开启即刻自动重连，无需重启 DSH。如需兼容旧版固件的 HTTP 回调，仍可追加 `--pair` 或在 `/ui` 配置回调地址。

## 发现与刷新

- 发现顺序：已验证缓存 → mDNS → UDP → 本机网段。已知地址读探测最多重试一次；扫描默认 16 并发、每地址 2 秒，控制请求仍串行。
- 找不到时：`--host IP` 直接探测，或 `--subnet 192.168.1.0/24 --scan-timeout 4`。网络范围需来自本机/用户，不盲扫常见网段；显式网段也约束缓存和 mDNS 候选，跳过 Linux 已断开的接口。
- 缓存：Linux/macOS 为 `$XDG_CACHE_HOME/yunmo/devices.txt`（默认 `~/.cache`）；Windows 为 `%LOCALAPPDATA%/yunmo/devices.txt`。可设 `YUNMO_CACHE_FILE`。缓存只提供候选地址，每次重新验证。
- Linux 使用接口信息，macOS 使用 `ifconfig`/可选 `dns-sd`，Windows 使用 PowerShell 网络 JSON；均可用 `--host`/`--subnet` 兜底。
- 布局始终先写后显示。`switch + refresh` 被合并为最后一次自动刷新：同页小窗口局刷，自定义页差分窗口达到全屏面积的 15% 或切页时全刷。可用 `show PAGE --refresh-mode full` 明确清屏，`partial` 仅用于受控诊断。HTTP 返回与回读确认的是设备状态，屏幕实际完成仍需观察或串口日志；全刷波形的多阶段闪烁并不等于提交了两次。

控制服务无认证，只用于可信局域网；不要把 8080 或本地代理暴露到公网。故障排查见 [pitfalls.md](references/pitfalls.md)。

## 视觉排版与图像处理（零依赖优先）

针对 296×128 黑白墨水屏与轻量模型（如 DeepSeek）提供确定性排版、防错校验与 1-bpp 图形渲染脚本，全部核心流程仅依赖 Python 3.10+ 标准库：

- `scripts/compose_page.py`：8 套零重叠预设版式（`clock / todo / quote / countdown / dashboard / status / photo / brief`），自动算坐标、折行与缺字清洗，支持 `--preview` 与 `--apply DEVICE_IP PAGE_ID`。
- `scripts/render_card.py`：5 套 1-bpp 设计师风格混合卡片（`clock-card / big-metric / sparkline / heatmap / poster-card`），支持圆角阴影卡片、反白胶囊标签、折线图、打卡热力图，并在时钟页自动保留原生 56px 实时走时与日期。
- `scripts/img_to_epaper.py`：通用图片转 1-bpp 墨水屏位图（支持 Atkinson 抖动、Floyd-Steinberg、Otsu 线稿与二维码硬阈值，带 Pillow 时支持 PNG/JPG/WebP，无 Pillow 时支持 BMP/PGM/PPM/PBM）。
- `scripts/quick_page_builder.py`：支持 `--check --strict --sanitize`（碰撞检测 + 缺字自动替换/剔除）与 `--preview out.png` 离线 2x 预览图。
- 量化美学规范与 Few-shot 示例见 [视觉美化手册](references/visual-playbook.md)。

## 可选功能与验证

- `pixel_art_generator.py`：25 个内置 24×24 图标。
- `zentangle_generator.py`：程序化线稿；依赖 NumPy，PNG 预览另需 Pillow。
- `quote_fetcher.py`：文案与去重（内置 `assets/quotes_fallback.json` 离线兜底）。`crash_log.py`：串口日志，需要 pyserial。
- 定时刷新仅在用户需要时配置；使用 Hermes 时按需读取 [定时任务说明](references/hermes-workflow.md) 和共享模板。

```bash
python3 -m unittest discover -s tests -v
python3 scripts/quick_page_builder.py 127.0.0.1 6 templates/hello.layout --check
```

可选依赖：`python3 -m pip install -r requirements-optional.txt`。Linux 可直接运行全套测试；跨系统核心测试见 `tests/test_control.py`，Windows/macOS 专用分支用模拟输入覆盖，实际环境仍需验证。

License: MIT
