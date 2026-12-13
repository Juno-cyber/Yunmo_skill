#!/usr/bin/env python3
"""Designer-grade 1-bpp hybrid card renderer for Yunmo (296x128) e-paper displays.

Produces Macintosh/TRMNL-style 1-bit graphic backdrops (rounded drop-shadow cards,
inverted pill badges, large crisp numbers, sparklines, habit heatmaps) paired with
native Yunmo text & dynamic_type=clock/date overlays.

Pure Python stdlib only — zero third-party dependencies required!

Card styles:
  clock-card   Rounded shadow backdrop + inverted badge + left note + LIVE native 56px clock & date
  big-metric   Shadow card + inverted ASCII badge + bold large value (e.g. '42', '26C') + CJK title/note
  sparkline    Shadow card + plotted trend curve with dots & min/max + CJK title/footer
  heatmap      Shadow card + GitHub-style habit check-in grid + CJK title & streak summary
  poster-card  Double-framed rounded card with subtle stipple header & centered CJK quote/title
  metric-grid  2x2 rounded shadow dashboard tiles with Bayer halftone strips + crisp metrics & CJK labels
  agent-brief  Editorial AI summary card with Bayer header, inverted badge, 3 bullet takeaways & footer
"""

import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from epaper_utils import (
    MonoCanvas,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    sanitize_text,
    truncate_text,
    wrap_text_lines,
)
from pixel_art_generator import ARTISTS, to_bitmap
import quick_page_builder as builder


def _q(text):
    cleaned = sanitize_text(str(text or "")).replace("\\", "/").replace('"', "'")
    return f'"{cleaned}"'


def _clean(text, default=""):
    val = sanitize_text(str(text or ""))
    return val if val else default


def _parse_numbers(raw):
    out = []
    if not raw:
        return out
    for tok in raw.replace("，", ",").replace(" ", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            out.append(float(tok))
        except ValueError:
            continue
    return out


def render_clock_card(args, asset_name):
    """Hybrid clock card: graphic left panel + blank right window for live 56px clock & date."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(6, 6, 124, 116, radius=6, filled=False, shadow=True)
    canvas.draw_stipple_rect(10, 10, 116, 18, step=2)
    badge = (args.badge or "YUNMO").upper()[:12]
    canvas.draw_pill_badge_ascii(badge, 14, 12, scale=1, pad_x=5, pad_y=2)

    if args.icon and args.icon in ARTISTS:
        canvas.blit_1bpp(to_bitmap(ARTISTS[args.icon]()), 24, 24, 16, 90)
        foot_x, foot_w = 46, 76
    else:
        foot_x, foot_w = 14, 108

    # Subtle outer frame on right, leaving interior pure white for live clock/date
    canvas.draw_rounded_rect(138, 6, 152, 116, radius=6, filled=False, shadow=False)

    title = truncate_text(_clean(args.title, "今日状态"), 16, 108)
    body = _clean(args.text or args.subtitle, "保持专注与节奏")
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
        f"text id=title text={_q(title)} x=14 y=34 font_size=16 max_width=108",
    ]
    for idx, ln in enumerate(wrap_text_lines(body, 12, 108, max_lines=2)):
        lines.append(f"text id=note{idx + 1} text={_q(ln)} x=14 y={56 + idx * 16} font_size=12 max_width=108")
    if args.footer:
        foot = truncate_text(_clean(args.footer), 12, foot_w)
        lines.append(f"text id=foot text={_q(foot)} x={foot_x} y=96 font_size=12 max_width={foot_w}")

    lines.append('text id=clock text="--:--" x=142 y=14 font_size=56 max_width=144 align=center dynamic=true dynamic_type=clock')
    lines.append('text id=date text="日期" x=142 y=88 font_size=14 max_width=144 align=center dynamic=true dynamic_type=date')
    lines.append("refresh")
    return canvas, "\n".join(lines) + "\n"


def render_big_metric(args, asset_name):
    """Hero number card (countdown days, temperature, focus timer, streak) with shadow frame."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(8, 8, 280, 112, radius=7, filled=False, shadow=True)
    badge = (args.badge or "METRIC").upper()[:14]
    canvas.draw_pill_badge_ascii(badge, 20, 18, scale=1, pad_x=6, pad_y=3)

    val_ascii = (args.value or "42").strip().upper()[:6]
    scale = 5 if len(val_ascii) <= 3 else (4 if len(val_ascii) <= 4 else 3)
    text_w = len(val_ascii) * 6 * scale - scale
    val_x = max(20, 20 + (116 - text_w) // 2)
    val_y = 44 + (54 - 7 * scale) // 2
    canvas.draw_big_digits(val_ascii, val_x, val_y, scale=scale, value=1)

    # Vertical dashed divider separating big number and Chinese context
    for y in range(20, 108, 4):
        canvas.draw_line(146, y, 146, min(107, y + 1), width=1, value=1)

    if args.progress is not None:
        pct = max(0, min(100, int(args.progress)))
        canvas.draw_rounded_rect(160, 88, 112, 10, radius=3, filled=False)
        fill_w = int(round(108 * pct / 100.0))
        if fill_w > 0:
            canvas.fill_rect(162, 90, fill_w, 6, 1)

    title = truncate_text(_clean(args.title, "重要里程碑"), 16, 118)
    body = _clean(args.text or args.subtitle, "一步一步稳步推进")
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
        f"text id=title text={_q(title)} x=158 y=20 font_size=16 max_width=118",
    ]
    for idx, ln in enumerate(wrap_text_lines(body, 12, 118, max_lines=2)):
        lines.append(f"text id=sub{idx + 1} text={_q(ln)} x=158 y={44 + idx * 16} font_size=12 max_width=118")
    if args.footer:
        foot = truncate_text(_clean(args.footer), 12, 118)
        fy = 102 if args.progress is not None else 92
        lines.append(f"text id=foot text={_q(foot)} x=158 y={fy} font_size=12 max_width=118")
    lines.append("refresh")
    return canvas, "\n".join(lines) + "\n"


def render_sparkline(args, asset_name):
    """Trend sparkline chart with plotted points, dotted reference lines, and min/max tags."""
    vals = _parse_numbers(args.values)
    if len(vals) < 2:
        vals = [18, 21, 20, 24, 26, 25, 28]
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or 1.0

    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(8, 6, 280, 116, radius=6, filled=False, shadow=True)
    badge = (args.badge or "TREND").upper()[:10]
    badge_w, _ = canvas.draw_pill_badge_ascii(badge, 18, 14, scale=1, pad_x=5, pad_y=2)

    # Chart box
    cx0, cy0, cw, ch = 22, 42, 210, 56
    # Subtle dotted horizontal baseline & mid-line
    for x in range(cx0, cx0 + cw, 4):
        canvas.set_pixel(x, cy0, 1)
        canvas.set_pixel(x, cy0 + ch // 2, 1)
    canvas.draw_line(cx0, cy0 + ch, cx0 + cw, cy0 + ch, width=1, value=1)

    pts = []
    n = len(vals)
    for idx, v in enumerate(vals):
        px = cx0 + int(round(idx * (cw - 8) / max(1, n - 1))) + 4
        py = cy0 + ch - 4 - int(round((v - vmin) / span * (ch - 8)))
        pts.append((px, py))

    for i in range(len(pts) - 1):
        canvas.draw_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width=2, value=1)
    for px, py in pts:
        canvas.draw_circle(px, py, 2, filled=True, value=1)

    # Right-side max / latest / min ASCII readouts
    def _fmt(v):
        return str(int(v)) if abs(v - round(v)) < 1e-6 else f"{v:.1f}"

    canvas.draw_ascii(f"H:{_fmt(vmax)}"[:7], 238, 42, scale=1, value=1)
    canvas.draw_ascii(f"N:{_fmt(vals[-1])}"[:7], 238, 64, scale=1, value=1)
    canvas.draw_ascii(f"L:{_fmt(vmin)}"[:7], 238, 86, scale=1, value=1)

    title_x = min(110, 18 + badge_w + 8)
    title_w = 278 - title_x
    title = truncate_text(_clean(args.title, "趋势记录"), 16, title_w)
    footer = truncate_text(_clean(args.footer, f"共 {n} 个数据点"), 12, 248)
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
        f"text id=title text={_q(title)} x={title_x} y=12 font_size=16 max_width={title_w}",
        f"text id=foot text={_q(footer)} x=22 y=104 font_size=12 max_width=252",
        "refresh",
    ]
    return canvas, "\n".join(lines) + "\n"


def render_heatmap(args, asset_name):
    """GitHub-style habit/check-in streak grid inside a crisp rounded shadow card."""
    raw = (args.cells or "1,1,1,0,1,1,1,1,1,0,1,1,1,1,1,1,0,1,1,1,1").replace("，", ",").replace(" ", ",")
    cells = []
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            continue
        cells.append(1 if tok not in ("0", "false", "False", ".") else 0)
    if not cells:
        cells = [1] * 14
    cells = cells[:42]  # up to 14 cols x 3 rows

    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(8, 6, 280, 116, radius=6, filled=False, shadow=True)
    badge = (args.badge or "HABIT").upper()[:10]
    badge_w, _ = canvas.draw_pill_badge_ascii(badge, 18, 14, scale=1, pad_x=5, pad_y=2)

    cols = 14
    cell_sz = 14
    gap = 4
    grid_x = 22
    grid_y = 40
    for idx, active in enumerate(cells):
        c = idx % cols
        r = idx // cols
        x = grid_x + c * (cell_sz + gap)
        y = grid_y + r * (cell_sz + gap)
        if active:
            canvas.draw_rounded_rect(x, y, cell_sz, cell_sz, radius=2, filled=True, value=1)
        else:
            canvas.draw_rounded_rect(x, y, cell_sz, cell_sz, radius=2, filled=False, value=1)

    done_n = sum(cells)
    title_x = min(110, 18 + badge_w + 8)
    title_w = 278 - title_x
    title = truncate_text(_clean(args.title, "习惯打卡"), 16, title_w)
    footer = truncate_text(_clean(args.footer, f"已坚持 {done_n}/{len(cells)} 天"), 12, 248)
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
        f"text id=title text={_q(title)} x={title_x} y=12 font_size=16 max_width={title_w}",
        f"text id=foot text={_q(footer)} x=22 y=104 font_size=12 max_width=252",
        "refresh",
    ]
    return canvas, "\n".join(lines) + "\n"


def render_poster_card(args, asset_name):
    """Editorial double-framed card with subtle stippled top accent and centered CJK message."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(6, 6, 284, 116, radius=8, filled=False, shadow=True)
    canvas.draw_stipple_rect(12, 12, 272, 16, step=2)
    badge = (args.badge or "NOTE").upper()[:14]
    bw, _ = canvas.draw_pill_badge_ascii(badge, 16, 13, scale=1, pad_x=6, pad_y=2)
    canvas.draw_line(14, 32, 282, 32, width=1, value=1)
    if args.icon and args.icon in ARTISTS:
        canvas.blit_1bpp(to_bitmap(ARTISTS[args.icon]()), 24, 24, 20, 50)
        tx, tw, align = 54, 222, "left"
    else:
        tx, tw, align = 20, 256, "center"

    text = _clean(args.text or args.title, "留白不是空白，而是给思考留出呼吸。")
    wrapped = wrap_text_lines(text, 16, tw, max_lines=2)
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
    ]
    start_y = 44 if len(wrapped) == 2 else 54
    for idx, ln in enumerate(wrapped):
        lines.append(f"text id=msg{idx + 1} text={_q(ln)} x={tx} y={start_y + idx * 22} font_size=16 max_width={tw} align={align}")
    if args.footer:
        foot = truncate_text(_clean(args.footer), 12, 256)
        lines.append(f"text id=foot text={_q(foot)} x=20 y=100 font_size=12 max_width=256 align={align}")
    lines.append("refresh")
    return canvas, "\n".join(lines) + "\n"


def _parse_kv_items(raw):
    items = []
    if not raw:
        return items
    for entry in raw.replace("，", ",").split(","):
        entry = entry.strip()
        if not entry:
            continue
        if ":" in entry or "：" in entry:
            sep = ":" if ":" in entry else "："
            k, v = entry.split(sep, 1)
            items.append((k.strip(), v.strip()))
        else:
            items.append((entry, "-"))
    return items


def render_metric_grid(args, asset_name):
    """2x2 rounded shadow metric dashboard with Bayer halftone header strips."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    pairs = _parse_kv_items(args.items)
    if not pairs:
        pairs = [("温度", "24C"), ("湿度", "55%"), ("专注", "3h"), ("待办", "2")]
    pairs = pairs[:4]

    coords = ((8, 6), (152, 6), (8, 67), (152, 67))
    tile_w, tile_h = 136, 55
    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
    ]
    for idx, (label, value) in enumerate(pairs):
        tx, ty = coords[idx]
        canvas.draw_rounded_rect(tx, ty, tile_w, tile_h, radius=5, filled=False, shadow=True)
        canvas.draw_bayer_rect(tx + 3, ty + 3, tile_w - 6, 13, shade=1)
        canvas.draw_line(tx + 2, ty + 17, tx + tile_w - 3, ty + 17, width=1, value=1)
        val_txt = truncate_text(_clean(value, "-"), 16, tile_w - 16)
        lbl_txt = truncate_text(_clean(label, f"指标{idx + 1}"), 12, tile_w - 14)
        # Clear a clean white pill behind the Chinese header label (classic Mac titlebar look)
        lbl_w = min(tile_w - 12, sum(12 if ord(ch) > 127 else 7 for ch in lbl_txt) + 6)
        canvas.fill_rect(tx + 5, ty + 3, lbl_w, 13, 0)
        lines.append(f"text id=k{idx + 1} text={_q(lbl_txt)} x={tx + 8} y={ty + 3} font_size=12 max_width={tile_w - 14}")
        lines.append(f"text id=v{idx + 1} text={_q(val_txt)} x={tx + 8} y={ty + 26} font_size=16 max_width={tile_w - 16} align=center")
    lines.append("refresh")
    return canvas, "\n".join(lines) + "\n"


def render_agent_brief(args, asset_name):
    """Editorial AI/Agent summary card with Bayer halftone header, badge, and 3 crisp bullet points."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    canvas.draw_rounded_rect(6, 6, 284, 116, radius=7, filled=False, shadow=True)
    canvas.draw_bayer_rect(10, 10, 276, 20, shade=1)
    badge = (args.badge or "BRIEF").upper()[:12]
    bw, _ = canvas.draw_pill_badge_ascii(badge, 14, 13, scale=1, pad_x=5, pad_y=2)
    canvas.draw_line(12, 33, 284, 33, width=1, value=1)

    title = truncate_text(_clean(args.title, "任务简报"), 14, max(80, 260 - bw))
    title_x = 20 + bw
    title_w = min(282 - title_x, sum(14 if ord(ch) > 127 else 8 for ch in title) + 8)
    canvas.fill_rect(title_x - 3, 11, title_w, 18, 0)
    raw_items = [tok.strip() for tok in (args.items or "").replace("，", ",").split(",") if tok.strip()]
    if not raw_items:
        fallback = _clean(args.text or args.subtitle, "已完成整理，等待确认下一步。")
        raw_items = wrap_text_lines(fallback, 12, 248, max_lines=3)
    bullets = raw_items[:3]

    lines = [
        "clear",
        f"image id=bg name={asset_name} x=0 y=0 w=296 h=128",
        f"text id=title text={_q(title)} x={title_x} y=12 font_size=14 max_width={max(80, 260 - bw)}",
    ]
    for idx, item in enumerate(bullets):
        by = 41 + idx * 20
        canvas.fill_rect(16, by + 4, 5, 5, 1)
        clean_item = truncate_text(_clean(item), 12, 252)
        lines.append(f"text id=pt{idx + 1} text={_q(clean_item)} x=26 y={by} font_size=12 max_width=254")

    if args.footer:
        canvas.draw_line(14, 101, 282, 101, width=1, value=1)
        foot = truncate_text(_clean(args.footer), 12, 260)
        lines.append(f"text id=foot text={_q(foot)} x=16 y=104 font_size=12 max_width=264 align=right")

    lines.append("refresh")
    return canvas, "\n".join(lines) + "\n"


STYLES = {
    "clock-card": render_clock_card,
    "big-metric": render_big_metric,
    "sparkline": render_sparkline,
    "heatmap": render_heatmap,
    "poster-card": render_poster_card,
    "metric-grid": render_metric_grid,
    "agent-brief": render_agent_brief,
}


def make_parser():
    parser = argparse.ArgumentParser(description="Render designer 1-bpp hybrid cards for Yunmo e-paper.")
    parser.add_argument("--list", action="store_true", help="list available card styles")
    parser.add_argument("--style", choices=sorted(STYLES), help="card visual style")
    parser.add_argument("--name", default="card_bg", help="on-device bitmap asset name (default card_bg)")
    parser.add_argument("--badge", help="short ASCII pill label (e.g. FOCUS, DAYS, TREND, HABIT)")
    parser.add_argument("--title", help="Chinese/ASCII heading")
    parser.add_argument("--subtitle", help="secondary text")
    parser.add_argument("--text", help="body message or quote")
    parser.add_argument("--footer", help="bottom footnote")
    parser.add_argument("--value", help="large ASCII hero value for big-metric (e.g. 42, 26C, 98%%)")
    parser.add_argument("--progress", type=int, help="optional 0-100 progress bar for big-metric")
    parser.add_argument("--values", help="comma-separated numbers for sparkline")
    parser.add_argument("--cells", help="comma-separated 0/1 flags for heatmap (up to 42)")
    parser.add_argument("--items", help="comma-separated items (label:value for metric-grid, bullet points for agent-brief)")
    parser.add_argument("--icon", help="optional 24x24 pixel art icon")
    parser.add_argument("--out-bin", help="write raw 4736-byte 1-bpp background bitmap here")
    parser.add_argument("--out-layout", help="write paired .layout DSL here")
    parser.add_argument("--preview", help="write full 2x composite preview PNG here")
    parser.add_argument("--apply", nargs=2, metavar=("DEVICE_IP", "PAGE_ID"),
                        help="upload bitmap and push hybrid layout to an existing custom page (2-15)")
    parser.add_argument("--backup", help="backup JSON path when using --apply")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--timeout", type=float, default=builder.DEFAULT_TIMEOUT)
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.list:
        print("Styles:", ", ".join(sorted(STYLES)))
        return 0
    if not args.style:
        parser.error("--style is required unless --list is used")
    if not builder.valid_image_name(args.name):
        raise builder.BuildError("--name must be a safe basename (letters, digits, '_' and '.', not .json)")

    canvas, layout_text = STYLES[args.style](args, args.name)
    raw = canvas.to_1bpp()
    target_page = int(args.apply[1]) if args.apply else 2
    commands = builder.parse_layout(layout_text, target_page, sanitize=True)

    if args.out_bin:
        with open(args.out_bin, "wb") as handle:
            handle.write(raw)
        print(f"Wrote bitmap: {args.out_bin} ({len(raw)} bytes)")
    if args.out_layout:
        with open(args.out_layout, "w", encoding="utf-8") as handle:
            handle.write(layout_text)
        print(f"Wrote layout: {args.out_layout}")
    elif not args.apply:
        sys.stdout.write(layout_text)

    if args.preview:
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            bin_path = os.path.join(tmpdir, args.name)
            with open(bin_path, "wb") as handle:
                handle.write(raw)
            builder.render_layout_preview(commands, args.preview, scale=2, asset_dir=tmpdir)
        print(f"Preview: {args.preview}")

    if args.apply:
        host, page_str = args.apply
        page = int(page_str)
        client = builder.DeviceClient(host, port=args.port, timeout=args.timeout)
        client.health()
        client.upload_image(args.name, raw)
        print(f"Uploaded bitmap: {args.name} ({len(raw)} bytes)")
        builder.build_page(client, page, layout_text, backup_path=args.backup, sanitize=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (builder.BuildError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
