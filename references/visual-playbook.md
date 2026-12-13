# 云墨 296×128 墨水屏视觉美化手册（Visual Playbook）

> 面向所有模型（尤其 DeepSeek / 轻量模型）的可执行排版手册。
> **核心铁律：能用脚本生成，就绝不手算像素坐标；能用 15 字说清，就绝不塞 60 字。**

---

## 一、优先选工具（不要从零手写 `.layout`）

| 用户想展示什么 | 首选工具 | 效果特点 |
|---|---|---|
| 待办清单 / 会议要点 / 简报 | `compose_page.py --preset todo` / `brief` | 自动算行距、勾选框、完成度进度条，零重叠 |
| 时钟 + 天气 / 问候 / 状态 | `render_card.py --style clock-card` 或 `compose_page.py --preset clock` | 左侧圆角阴影卡片 + 右侧**原生 56px 实时时钟 & 日期** |
| 倒数日 / 纪念日 / 核心数字 | `render_card.py --style big-metric` | 阴影卡片 + 反白胶囊标签 + 巨型数字 + 进度条 |
| 趋势曲线（气温/体重/专注时长） | `render_card.py --style sparkline` | 自动绘制像素折线图 + 最高/最新/最低读数 |
| 习惯打卡 / 学习连续记录 | `render_card.py --style heatmap` | GitHub 风格圆角打卡格子 + 坚持天数 |
| 每日金句 / 桌面格言 / 问候卡片 | `render_card.py --style poster-card` 或 `compose_page.py --preset quote` | 自动选字号（16/14/12px）+ 居中留白 + 规范脚注 |
| 桌面状态牌（专注中 / 开会中 / 勿扰） | `compose_page.py --preset status` | 双线外框 + 24×24 图标 + 高对比标题 |
| 4 格数据仪表盘 / AI 任务简报卡 | `render_card.py --style metric-grid` / `agent-brief` | Bayer 4×4 网点底纹标题条 + 圆角阴影卡片 + 清晰原生中文 |
| 用户发来的照片 / 插画 / 二维码 | `img_to_epaper.py`（配图时叠加 `compose_page.py --preset photo`） | 内置自动对比度 + 抖动前锐化（`--sharpen 50`）：风景/日常选 `atkinson`、人像/光影选 `floyd`、复古网点海报选 `bayer`、漫画线稿选 `lineart`、二维码选 `crisp` |
| 凭空创作复杂艺术图（山水/光影/插画，无原图） | 先用 Python 生成 296×128 灰度 PGM/PNG，再经 `img_to_epaper.py --mode atkinson\|floyd\|bayer --upload` | 绝不用 `rect/line` 简陋拼接复杂图案；程序生成灰度图 + 抖动可呈现完整水墨与立体层次 |
| 仅改页面上某一条已有文字 | `yunmo.py IP call fridge.page.element.control` (`action=update`) | 不清屏、局部刷新，最快最省电 |

---

## 二、5 条量化美学铁律（直接照做）

1. **先压缩文案，再上屏**
   - 墨水屏不是聊天框。把用户的一长段话提炼成：**标题 ≤ 8 字** + **正文 ≤ 2 行（每行 ≤ 14 字）** + **脚注 ≤ 16 字**，全屏总字数尽量 **≤ 35 字**。
2. **每屏最多 3 个视觉层级，留白 ≥ 40%**
   - 3 层 = 标题/标签 + 核心主体（大数字/图标/待办/短句）+ 一行轻脚注。
   - 不要把 296×128 塞满；四周安全留白 `x∈[10,286]`、`y∈[6,122]`。
3. **动态时间必须用原生元素**
   - 只要涉及实时时间/日期，必须保留 `dynamic=true dynamic_type=clock`（56px）和 `dynamic_type=date`（14px），**严禁把时间画死在图片里**。
4. **严禁固件缺字字符**
   - 固件 `wqy gb2312` 字库会静默丢弃或挤坏 `·`、`・`、`—`、`…` 和 Emoji。
   - 统一用 ASCII `-` 或 `/` 分隔；推屏前尽量加 `--sanitize` 自动清洗。
5. **手写 `.layout` 时必过两道关**
   - `quick_page_builder.py IP PAGE FILE --check --strict --sanitize`
   - 若要确认版面观感，可加 `--preview /tmp/preview.png` 生成 2 倍离线模拟图。

---

## 三、常见错误 vs 推荐做法（Few-shot 示范）

### 示例 1：用户发来一段啰嗦的待办
- **用户说**：“帮我在墨水屏上记一下今天要干的事，早上要把周报发给老板，中午记得去楼下取顺丰快递，然后下午三点还要改一下前端那个登录弹窗的 bug，对了周报我已经发完了。”
- ❌ **差做法**：把原话一字不改塞成 5 行 12px 小字，手写坐标导致文字超出 128px 高度或互相重叠。
- ✅ **好做法**（先提炼短词，直接用 `compose_page.py`）：
```bash
python3 scripts/compose_page.py --preset todo \
  --title "今日待办" \
  --items "发送周报,楼下取顺丰快递,修复登录弹窗Bug" \
  --done 1 --footer "15:00 前完成" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json
```

### 示例 2：用户想要一个好看的桌面时钟页
- **用户说**：“给我做一个好看点的桌面时钟，左边提醒我多喝水，今天北京晴 24 度。”
- ❌ **差做法**：把“14:30”当静态文字写死，或纯白底放两行干巴巴文字。
- ✅ **好做法**（用 `render_card.py` 做圆角阴影卡片 + 保留右侧原生 56px 实时走时）：
```bash
python3 scripts/render_card.py --style clock-card \
  --name clock_bg --badge "BEIJING" --icon coffee \
  --title "晴 24C" --text "记得多喝温水，保持轻松节奏" --footer "桌面模式" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json
```

### 示例 3：用户想放倒数日 / 纪念日 / 目标进度
- **用户说**：“帮我显示一下距离考研还有 42 天，目前复习进度大概 70% 了。”
- ❌ **差做法**：全屏只有一行 16px 字 `距离考研还有42天，复习进度70%`，毫无视觉重点。
- ✅ **好做法**（用 `big-metric` 突出巨型 `42` + 进度条 + 阴影卡片）：
```bash
python3 scripts/render_card.py --style big-metric \
  --name exam_bg --badge "DAYS LEFT" --value "42" --progress 70 \
  --title "考研倒计时" --text "稳住节奏，每天进步一点" --footer "已完成 70%" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json
```

### 示例 4：用户发来一张照片 / 二维码想显示在墨水屏上
- **用户说**：“把这张桌宠照片放到云墨上，旁边写一句‘欢迎回家’。”
- ✅ **好做法**（照片用 `atkinson` 抖动，二维码用 `crisp`，线稿用 `lineart`）：
```bash
python3 scripts/img_to_epaper.py /path/to/pet.jpg --w 96 --h 96 --mode atkinson --fit cover \
  --upload DEVICE_IP --name pet_art
python3 scripts/compose_page.py --preset photo \
  --image pet_art --image-w 96 --image-h 96 --frame \
  --title "欢迎回家" --text "休息一下，今天辛苦了" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json
```

### 示例 5：用户想看最近一周的数据趋势或习惯打卡
- **用户说**：“帮我把最近 7 天的专注小时数画在屏幕上：2, 3.5, 3, 4.5, 4, 5, 4.5。”
- ✅ **好做法**：
```bash
python3 scripts/render_card.py --style sparkline \
  --name focus_bg --badge "FOCUS HRS" \
  --values "2,3.5,3,4.5,4,5,4.5" \
  --title "本周专注时长" --footer "近 7 天趋势 (单位: 小时)" \
  --apply DEVICE_IP PAGE_ID --backup /tmp/before.json
```

---

## 四、如果必须手写 `.layout`，牢记 4 个避坑点

1. **全屏居中必须写 `x=10 max_width=276 align=center`**，绝不要写 `x=148 align=center`（`x` 是文本框左边缘，不是中点）。
2. **水平分割线用 `hline id=sep x1=14 x2=282 y=32 width=1`**，不要用 `line` 漏写 `y1/y2`。
3. **每行中文估算宽度**：16px 每行最多 ~16–17 字，14px 最多 ~19 字，12px 最多 ~22 字。
4. **先检查再推屏**：务必先运行 `quick_page_builder.py IP PAGE FILE --check --strict --sanitize`。
