#!/usr/bin/env python3
"""High-level semantic page composer for Yunmo (296x128) e-paper displays.

Designed so any LLM (including lightweight models like DeepSeek) can generate clean,
zero-overlap, firmware-safe e-paper layouts without hand-calculating pixel coordinates.

Pure Python stdlib only. Supports 8 curated presets:
  clock      Live 56px Fredoka clock + date + left greeting/weather/icon card
  todo       Title + progress bar + up to 4 checkbox tasks
  quote      Minimalist poster with auto-sized wrapped quote + source footer + icon
  countdown  Framed countdown/anniversary card with days highlight + progress bar
  dashboard  2-3 KPI cards OR mini vertical bar chart (e.g. --bars "一:3,二:5,三:2")
  status     High-contrast desktop status sign (专注中 / 开会中 / 休息一下)
  photo      Uploaded 1-bpp image + right-hand title/note caption
  brief      Structured 3-bullet daily briefing / summary card
"""

import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from epaper_utils import (
    estimate_text_width,
    sanitize_text,
    truncate_text,
    wrap_text_lines,
)
from pixel_art_generator import ARTISTS
import quick_page_builder as builder


def _q(text):
    """Quote a DSL string value safely."""
    cleaned = sanitize_text(str(text or "")).replace("\\", "/").replace('"', "'")
    return f'"{cleaned}"'


def _clean(text, default=""):
    val = sanitize_text(str(text or ""))
    return val if val else default


def _split_csv(value):
    if not value:
        return []
    # Accept both ASCII comma, Chinese comma, semicolon, or pipe.
    normalized = value.replace("，", ",").replace("；", ",").replace(";", ",").replace("|", ",")
    return [item.strip() for item in normalized.split(",") if item.strip()]


def _pick_icon(name, fallback="star"):
    if name and name in ARTISTS:
        return name
    return fallback


def compose_clock(args):
    """Right-side native 56px Fredoka clock + 14px date; left-side status/weather/note."""
    lines = ["clear"]
    icon = args.icon
    if icon and icon in ARTISTS:
        lines.append(f"pixart id=icon art={icon} x=14 y=14")
        title_x, title_w = 44, 84
    else:
        title_x, title_w = 14, 114

    title = truncate_text(_clean(args.title, "今日"), 16, title_w)
    lines.append(f"text id=title text={_q(title)} x={title_x} y=16 font_size=16 max_width={title_w}")

    body = _clean(args.text or args.subtitle, "保持专注")
    body_lines = wrap_text_lines(body, 12, 114, max_lines=3)
    for idx, line_txt in enumerate(body_lines):
        y = 50 + idx * 17
        lines.append(f"text id=note{idx + 1} text={_q(line_txt)} x=14 y={y} font_size=12 max_width=114")

    if args.footer:
        foot = truncate_text(_clean(args.footer), 12, 114)
        lines.append(f"text id=foot text={_q(foot)} x=14 y=106 font_size=12 max_width=114")

    # Vertical divider separating info card and live native clock
    lines.append("line id=vsep x1=134 x2=134 y1=12 y2=116 width=1")
    lines.append('text id=clock text="--:--" x=140 y=12 font_size=56 max_width=150 align=center dynamic=true dynamic_type=clock')
    lines.append('text id=date text="日期" x=140 y=86 font_size=14 max_width=150 align=center dynamic=true dynamic_type=date')
    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_todo(args):
    """Header + optional completion progress bar + up to 4 crisp checkbox tasks."""
    raw_items = _split_csv(args.items)
    if not raw_items:
        raw_items = ["完成最重要的一件事", "起身活动五分钟", "给今天留一点空白"]
    items = raw_items[:4]

    parsed = []
    done_count = max(0, int(args.done or 0))
    for idx, raw in enumerate(items):
        checked = False
        text = raw
        for prefix in ("[x]", "[X]", "✓", "√", "已完成:", "完成:"):
            if text.startswith(prefix):
                checked = True
                text = text[len(prefix) :].strip()
                break
        if not checked and idx < done_count:
            checked = True
        parsed.append((checked, _clean(text, f"任务{idx + 1}")))

    total = len(parsed)
    completed = sum(1 for c, _ in parsed if c)
    title = truncate_text(_clean(args.title, "今日待办"), 16, 170)

    lines = ["clear"]
    lines.append(f"text id=title text={_q(title)} x=14 y=8 font_size=16 max_width=170")
    progress_txt = f"{completed}/{total}"
    lines.append(f"text id=prog_txt text={_q(progress_txt)} x=190 y=10 font_size=12 max_width=40 align=right")

    # Compact progress bar on the top right
    bar_x, bar_y, bar_w, bar_h = 236, 12, 46, 8
    lines.append(f"rect id=pbar_bg x={bar_x} y={bar_y} w={bar_w} h={bar_h} filled=false")
    fill_w = int(round((bar_w - 2) * completed / max(1, total)))
    if fill_w > 0:
        lines.append(f"rect id=pbar_fg x={bar_x + 1} y={bar_y + 1} w={fill_w} h={bar_h - 2} filled=true")

    lines.append("hline id=sep x1=14 x2=282 y=30 width=1")

    step = 22 if total <= 4 else 20
    start_y = 40 if total <= 3 else 36
    for idx, (checked, text) in enumerate(parsed):
        y = start_y + idx * step
        box_y = y + 2
        lines.append(f"rect id=cb{idx + 1} x=16 y={box_y} w=9 h=9 filled={'true' if checked else 'false'}")
        shown = truncate_text(text, 14 if total <= 3 else 12, 244)
        fs = 14 if total <= 3 else 12
        lines.append(f"text id=item{idx + 1} text={_q(shown)} x=34 y={y} font_size={fs} max_width=248")

    if args.footer and total <= 3:
        foot = truncate_text(_clean(args.footer), 12, 268)
        lines.append(f"text id=foot text={_q(foot)} x=14 y=109 font_size=12 max_width=268")
    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_quote(args):
    """Poster layout with auto-selected font size, clean framing, icon, and source footer."""
    text = _clean(args.text or args.title, "把今天过成自己喜欢的样子。")
    footer = _clean(args.footer or args.subtitle, "")
    icon = args.icon

    lines = ["clear"]
    if args.frame:
        lines.append("rect id=frame x=8 y=8 w=280 h=112 filled=false")

    has_icon = bool(icon and icon in ARTISTS)
    if has_icon:
        lines.append(f"pixart id=icon art={icon} x=20 y=46")
        text_x, text_w, align = 56, 224, "left"
    else:
        text_x, text_w, align = 18, 260, "center"

    # Auto-pick 16px for punchy quotes, 14px for medium, 12px for longer ones
    w16 = estimate_text_width(text, 16)
    if w16 <= text_w * 2:
        fs, max_ln = 16, 2
    elif estimate_text_width(text, 14) <= text_w * 3:
        fs, max_ln = 14, 3
    else:
        fs, max_ln = 12, 3

    wrapped = wrap_text_lines(text, fs, text_w, max_lines=max_ln)
    block_h = len(wrapped) * (fs + 4) - 4
    avail_top = 18
    avail_bottom = 94 if footer else 110
    start_y = max(avail_top, avail_top + (avail_bottom - avail_top - block_h) // 2)

    for idx, line_txt in enumerate(wrapped):
        y = start_y + idx * (fs + 4)
        lines.append(f"text id=q{idx + 1} text={_q(line_txt)} x={text_x} y={y} font_size={fs} max_width={text_w} align={align}")

    if footer:
        lines.append("hline id=sep x1=24 x2=272 y=97 width=1")
        foot_txt = truncate_text(footer, 12, 248)
        lines.append(f"text id=src text={_q(foot_txt)} x=24 y=103 font_size=12 max_width=248 align={align}")
    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_countdown(args):
    """Framed countdown/milestone card with highlighted days/value and optional progress bar."""
    title = truncate_text(_clean(args.title, "重要日子"), 16, 200)
    value = truncate_text(_clean(args.value or args.text, "30 天"), 16, 120)
    subtitle = truncate_text(_clean(args.subtitle, "距离目标"), 12, 240)
    footer = truncate_text(_clean(args.footer, ""), 12, 248)
    icon = _pick_icon(args.icon, "star")

    lines = ["clear"]
    lines.append("rect id=card x=10 y=8 w=276 h=112 filled=false")
    lines.append(f"pixart id=icon art={icon} x=22 y=18")
    lines.append(f"text id=sub text={_q(subtitle)} x=56 y=16 font_size=12 max_width=216")
    lines.append(f"text id=title text={_q(title)} x=56 y=34 font_size=16 max_width=216")
    lines.append("hline id=sep x1=22 x2=274 y=58 width=1")

    lines.append(f"text id=val text={_q(value)} x=22 y=68 font_size=16 max_width=252 align=center")

    if args.progress is not None:
        pct = max(0, min(100, int(args.progress)))
        bx, by, bw, bh = 32, 92, 232, 8
        lines.append(f"rect id=pbg x={bx} y={by} w={bw} h={bh} filled=false")
        fw = int(round((bw - 2) * pct / 100.0))
        if fw > 0:
            lines.append(f"rect id=pfg x={bx + 1} y={by + 1} w={fw} h={bh - 2} filled=true")
        if footer:
            lines.append(f"text id=foot text={_q(footer)} x=22 y=104 font_size=12 max_width=252 align=center")
    elif footer:
        lines.append(f"text id=foot text={_q(footer)} x=22 y=96 font_size=12 max_width=252 align=center")

    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_dashboard(args):
    """Multi-metric KPI summary OR mini vertical bar chart built with crisp native primitives."""
    title = truncate_text(_clean(args.title, "数据概览"), 16, 200)
    footer = truncate_text(_clean(args.footer, ""), 12, 120)

    lines = ["clear"]
    lines.append(f"text id=title text={_q(title)} x=14 y=8 font_size=16 max_width=190")
    if footer:
        lines.append(f"text id=tag text={_q(footer)} x=196 y=10 font_size=12 max_width=86 align=right")
    lines.append("hline id=sep x1=14 x2=282 y=30 width=1")

    if args.bars:
        pairs = []
        for entry in _split_csv(args.bars)[:6]:
            if ":" in entry:
                lbl, raw_v = entry.split(":", 1)
            elif "=" in entry:
                lbl, raw_v = entry.split("=", 1)
            else:
                lbl, raw_v = entry, "1"
            try:
                num = max(0.0, float(raw_v.strip()))
            except ValueError:
                num = 1.0
            pairs.append((_clean(lbl, "-"), num))
        if pairs:
            max_v = max(v for _, v in pairs) or 1.0
            count = len(pairs)
            area_x, area_w = 18, 260
            slot_w = area_w // count
            bar_w = min(24, max(12, slot_w - 14))
            base_y = 100
            max_h = 58
            lines.append(f"hline id=axis x1={area_x} x2={area_x + area_w} y={base_y + 2} width=1")
            for idx, (lbl, val) in enumerate(pairs):
                cx = area_x + idx * slot_w + slot_w // 2
                bx = cx - bar_w // 2
                bh = max(3, int(round(max_h * val / max_v)))
                by = base_y - bh
                lines.append(f"rect id=b{idx + 1} x={bx} y={by} w={bar_w} h={bh} filled=true")
                short_lbl = truncate_text(lbl, 12, slot_w - 2, suffix="")
                lx = area_x + idx * slot_w
                lines.append(f"text id=l{idx + 1} text={_q(short_lbl)} x={lx} y=106 font_size=12 max_width={slot_w} align=center")
            lines.append("refresh")
            return "\n".join(lines) + "\n"

    # KPI card mode: --metrics "温度:26C,湿度:55%,空气:优"
    raw_metrics = _split_csv(args.metrics or args.items)
    if not raw_metrics:
        raw_metrics = ["温度:24C", "湿度:52%", "空气:优"]
    cards = []
    for entry in raw_metrics[:3]:
        if ":" in entry:
            k, v = entry.split(":", 1)
        elif "=" in entry:
            k, v = entry.split("=", 1)
        else:
            k, v = "指标", entry
        cards.append((_clean(k, "项"), _clean(v, "-")))

    n = len(cards)
    gap = 8
    total_w = 268
    card_w = (total_w - gap * (n - 1)) // n
    for idx, (k, v) in enumerate(cards):
        cx = 14 + idx * (card_w + gap)
        lines.append(f"rect id=c{idx + 1} x={cx} y=40 w={card_w} h=74 filled=false")
        kt = truncate_text(k, 12, card_w - 8)
        vt = truncate_text(v, 16, card_w - 8)
        lines.append(f"text id=k{idx + 1} text={_q(kt)} x={cx + 4} y=50 font_size=12 max_width={card_w - 8} align=center")
        lines.append(f"text id=v{idx + 1} text={_q(vt)} x={cx + 4} y=78 font_size=16 max_width={card_w - 8} align=center")

    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_status(args):
    """High-contrast desktop status sign (e.g. 专注中 / 开会中 / 休息一下)."""
    title = truncate_text(_clean(args.title or args.text, "专注中"), 16, 180)
    subtitle = truncate_text(_clean(args.subtitle, "请稍后联系"), 14, 180)
    footer = truncate_text(_clean(args.footer, ""), 12, 240)
    icon = _pick_icon(args.icon, "bolt")

    lines = ["clear"]
    lines.append("rect id=outer x=8 y=8 w=280 h=112 filled=false")
    lines.append("rect id=inner x=12 y=12 w=272 h=104 filled=false")
    lines.append(f"pixart id=icon art={icon} x=30 y=40")
    lines.append("line id=vsep x1=68 x2=68 y1=26 y2=88 width=1")
    lines.append(f"text id=title text={_q(title)} x=82 y=30 font_size=16 max_width=192")
    lines.append(f"text id=sub text={_q(subtitle)} x=82 y=58 font_size=14 max_width=192")
    if footer:
        lines.append("hline id=hsep x1=24 x2=272 y=92 width=1")
        lines.append(f"text id=foot text={_q(footer)} x=24 y=98 font_size=12 max_width=248 align=center")
    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_photo(args):
    """Uploaded 1-bpp image + neatly aligned right-side caption."""
    if not args.image:
        raise builder.BuildError("photo preset requires --image ASSET_NAME")
    iw = int(args.image_w or 96)
    ih = int(args.image_h or 96)
    ix = 12
    iy = max(6, (128 - ih) // 2)

    lines = ["clear"]
    lines.append(f"image id=art name={args.image} x={ix} y={iy} w={iw} h={ih}")
    if args.frame and ix >= 2 and iy >= 2 and ix + iw + 2 <= 296 and iy + ih + 2 <= 128:
        lines.append(f"rect id=art_box x={ix - 2} y={iy - 2} w={iw + 4} h={ih + 4} filled=false")

    text_x = ix + iw + 12
    text_w = 286 - text_x
    if text_w >= 64:
        title = truncate_text(_clean(args.title, "今日画面"), 16, text_w)
        lines.append(f"text id=title text={_q(title)} x={text_x} y=16 font_size=16 max_width={text_w}")
        lines.append(f"hline id=sep x1={text_x} x2=284 y=38 width=1")
        body = _clean(args.text or args.subtitle, "")
        if body:
            for idx, ln in enumerate(wrap_text_lines(body, 12, text_w, max_lines=3)):
                lines.append(f"text id=body{idx + 1} text={_q(ln)} x={text_x} y={48 + idx * 17} font_size=12 max_width={text_w}")
        if args.footer:
            foot = truncate_text(_clean(args.footer), 12, text_w)
            lines.append(f"text id=foot text={_q(foot)} x={text_x} y=106 font_size=12 max_width={text_w}")
    lines.append("refresh")
    return "\n".join(lines) + "\n"


def compose_brief(args):
    """Structured 3-bullet daily briefing / news / summary card."""
    title = truncate_text(_clean(args.title, "今日简报"), 16, 190)
    footer = truncate_text(_clean(args.footer, ""), 12, 90)
    bullets = _split_csv(args.items or args.text)
    if not bullets:
        bullets = ["核心事项已就绪", "保持轻盈节奏", "记得适时休息"]
    bullets = bullets[:3]

    lines = ["clear"]
    lines.append(f"text id=title text={_q(title)} x=14 y=8 font_size=16 max_width=190")
    if footer:
        lines.append(f"text id=tag text={_q(footer)} x=204 y=10 font_size=12 max_width=78 align=right")
    lines.append("hline id=sep x1=14 x2=282 y=30 width=1")

    for idx, item in enumerate(bullets):
        y = 40 + idx * 27
        lines.append(f"rect id=dot{idx + 1} x=16 y={y + 4} w=5 h=5 filled=true")
        shown = truncate_text(_clean(item), 14, 252)
        lines.append(f"text id=b{idx + 1} text={_q(shown)} x=28 y={y} font_size=14 max_width=254")
    lines.append("refresh")
    return "\n".join(lines) + "\n"


PRESETS = {
    "clock": compose_clock,
    "todo": compose_todo,
    "quote": compose_quote,
    "countdown": compose_countdown,
    "dashboard": compose_dashboard,
    "status": compose_status,
    "photo": compose_photo,
    "brief": compose_brief,
}


def make_parser():
    parser = argparse.ArgumentParser(description="Compose validated, zero-overlap Yunmo e-paper pages from presets.")
    parser.add_argument("--list", action="store_true", help="list available presets and icons")
    parser.add_argument("--preset", choices=sorted(PRESETS), help="layout preset name")
    parser.add_argument("--title", help="primary heading (short, <= 12 CJK chars recommended)")
    parser.add_argument("--subtitle", help="secondary label or subheading")
    parser.add_argument("--text", help="body text or quote")
    parser.add_argument("--footer", help="bottom footnote or right-top tag")
    parser.add_argument("--items", help="comma/semicolon/pipe-separated list for todo or brief")
    parser.add_argument("--done", type=int, default=0, help="number of leading completed todo items")
    parser.add_argument("--value", help="highlighted value for countdown (e.g. '42 天')")
    parser.add_argument("--progress", type=int, help="0-100 progress bar value for countdown")
    parser.add_argument("--metrics", help="comma-separated key:value KPIs for dashboard (max 3)")
    parser.add_argument("--bars", help="comma-separated label:num bar chart items for dashboard (max 6)")
    parser.add_argument("--icon", help="24x24 pixel art icon name (see --list)")
    parser.add_argument("--image", help="uploaded 1-bpp bitmap asset name (for photo preset)")
    parser.add_argument("--image-w", type=int, default=96, help="bitmap width in px (default 96)")
    parser.add_argument("--image-h", type=int, default=96, help="bitmap height in px (default 96)")
    parser.add_argument("--frame", action="store_true", help="add a clean 1px border frame")
    parser.add_argument("--out", help="write generated .layout file to this path (default stdout)")
    parser.add_argument("--preview", help="write an offline 296x128 preview PNG to this path")
    parser.add_argument("--apply", nargs=2, metavar=("DEVICE_IP", "PAGE_ID"),
                        help="directly validate and push to an existing custom page (2-15)")
    parser.add_argument("--backup", help="backup JSON path when using --apply")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--timeout", type=float, default=builder.DEFAULT_TIMEOUT)
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.list:
        print("Presets:", ", ".join(sorted(PRESETS)))
        print("Icons  :", ", ".join(sorted(ARTISTS)))
        return 0
    if not args.preset:
        parser.error("--preset is required unless --list is used")

    layout_text = PRESETS[args.preset](args)
    target_page = int(args.apply[1]) if args.apply else 2
    commands = builder.parse_layout(layout_text, target_page, sanitize=True)
    warnings = builder.analyze_layout_warnings(commands)
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(layout_text)
        print(f"Wrote: {args.out}")
    elif not args.apply:
        sys.stdout.write(layout_text)

    if args.preview:
        builder.render_layout_preview(commands, args.preview, scale=2)
        print(f"Preview: {args.preview}")

    if args.apply:
        host, page_str = args.apply
        page = int(page_str)
        client = builder.DeviceClient(host, port=args.port, timeout=args.timeout)
        client.health()
        builder.build_page(client, page, layout_text, backup_path=args.backup, sanitize=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (builder.BuildError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
