#!/usr/bin/env python3
"""Convert images into Yunmo 1-bpp e-paper bitmaps (MSB-first, 1=black, 0=white).

Supports PNG/JPG/WebP/GIF/BMP via Pillow (optional) and PGM/PPM/PBM/uncompressed BMP
via Python stdlib fallback.

Modes:
  atkinson  Atkinson error diffusion (default; clean highlights, ideal for e-paper photos)
  floyd     Floyd-Steinberg dithering (rich midtone gradients)
  bayer     Ordered 4x4 Bayer halftone (crisp geometric/editorial texture without worms)
  lineart   Auto-contrast + Otsu threshold (ideal for sketches, manga, icons, logos)
  crisp     Nearest-neighbor + hard threshold (ideal for QR codes & pixel art)

Examples:
  python3 scripts/img_to_epaper.py photo.jpg --w 96 --h 96 --mode atkinson --preview out.png --out art.bin
  python3 scripts/img_to_epaper.py qr.png --w 96 --h 96 --mode crisp --upload 192.168.1.20 --name wifi_qr
"""

import argparse
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from epaper_utils import pack_1bpp, write_grayscale_png
import quick_page_builder as builder


def _read_pnm_tokens(data):
    """Parse PNM (P1-P6) header tokens, skipping # comments."""
    idx = 0
    n = len(data)
    tokens = []
    while len(tokens) < 4 and idx < n:
        while idx < n and data[idx] in b" \t\r\n":
            idx += 1
        if idx < n and data[idx] == ord("#"):
            while idx < n and data[idx] != ord("\n"):
                idx += 1
            continue
        start = idx
        while idx < n and data[idx] not in b" \t\r\n#":
            idx += 1
        if idx > start:
            tokens.append(data[start:idx].decode("ascii"))
            if len(tokens) == 1 and tokens[0] in ("P1", "P4"):
                # PBM has no maxval token
                if len(tokens) == 3:
                    break
        if tokens and tokens[0] in ("P1", "P4") and len(tokens) == 3:
            break
    if idx < n and data[idx] in b" \t\r\n":
        idx += 1
    return tokens, idx


def _load_pnm_gray(data):
    tokens, offset = _read_pnm_tokens(data)
    if len(tokens) < 3:
        raise builder.BuildError("invalid PNM image header")
    magic = tokens[0]
    w, h = int(tokens[1]), int(tokens[2])
    if w <= 0 or h <= 0 or w > 8192 or h > 8192:
        raise builder.BuildError("invalid PNM image dimensions")
    if magic == "P5":
        maxval = int(tokens[3])
        pixels = data[offset : offset + w * h]
        if len(pixels) < w * h:
            raise builder.BuildError("truncated P5 PGM image")
        scale = 255.0 / max(1, maxval)
        return [[int(round(pixels[y * w + x] * scale)) for x in range(w)] for y in range(h)]
    if magic == "P6":
        maxval = int(tokens[3])
        pixels = data[offset : offset + w * h * 3]
        if len(pixels) < w * h * 3:
            raise builder.BuildError("truncated P6 PPM image")
        scale = 255.0 / max(1, maxval)
        rows = []
        for y in range(h):
            row = []
            base = y * w * 3
            for x in range(w):
                r, g, b = pixels[base + x * 3], pixels[base + x * 3 + 1], pixels[base + x * 3 + 2]
                row.append(int(round((0.299 * r + 0.587 * g + 0.114 * b) * scale)))
            rows.append(row)
        return rows
    if magic == "P2":
        maxval = int(tokens[3])
        vals = [int(tok) for tok in data[offset:].decode("ascii").split()]
        scale = 255.0 / max(1, maxval)
        return [[int(round(vals[y * w + x] * scale)) for x in range(w)] for y in range(h)]
    if magic == "P4":
        row_bytes = (w + 7) // 8
        rows = []
        for y in range(h):
            base = offset + y * row_bytes
            row = []
            for x in range(w):
                bit = (data[base + (x >> 3)] >> (7 - (x & 7))) & 1
                row.append(0 if bit else 255)
            rows.append(row)
        return rows
    raise builder.BuildError(f"unsupported PNM format {magic!r}")


def _load_bmp_gray(data):
    """Minimal stdlib reader for uncompressed 24/32-bit BMP images."""
    if len(data) < 54 or data[:2] != b"BM":
        raise builder.BuildError("invalid BMP file")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    w, h = struct.unpack_from("<ii", data, 18)
    bpp = struct.unpack_from("<H", data, 28)[0]
    compression = struct.unpack_from("<I", data, 30)[0]
    if compression != 0 or bpp not in (24, 32):
        raise builder.BuildError(f"unsupported BMP compression={compression} bpp={bpp}; install Pillow for full format support")
    top_down = h < 0
    h = abs(h)
    if w <= 0 or h <= 0 or w > 8192 or h > 8192:
        raise builder.BuildError("invalid BMP dimensions")
    step = bpp // 8
    stride = ((w * step) + 3) & ~3
    rows = []
    for row_idx in range(h):
        src_y = row_idx if top_down else (h - 1 - row_idx)
        base = pixel_offset + src_y * stride
        row = []
        for x in range(w):
            b, g, r = data[base + x * step], data[base + x * step + 1], data[base + x * step + 2]
            row.append(int(round(0.299 * r + 0.587 * g + 0.114 * b)))
        rows.append(row)
    return rows


def load_grayscale(path):
    """Load an image into a 2D list of 0..255 grayscale ints (0=black, 255=white)."""
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                gray = bg.convert("L")
            else:
                gray = img.convert("L")
            w, h = gray.size
            flat = list(gray.getdata())
            return [flat[y * w : (y + 1) * w] for y in range(h)]
    except ImportError:
        pass

    with open(path, "rb") as handle:
        raw = handle.read()
    if raw[:2] == b"BM":
        return _load_bmp_gray(raw)
    if len(raw) >= 2 and raw[0:1] == b"P" and raw[1:2] in b"123456":
        return _load_pnm_gray(raw)
    raise builder.BuildError(
        "Pillow is required to decode PNG/JPG/WebP images. Install it with: python3 -m pip install Pillow"
    )


def resize_gray(rows, target_w, target_h, fit="contain", nearest=False):
    """Resize grayscale 2D grid to (target_w, target_h) with contain/cover/stretch framing."""
    src_h = len(rows)
    src_w = len(rows[0]) if src_h else 0
    if src_w <= 0 or src_h <= 0:
        raise builder.BuildError("empty source image")

    def sample(sx, sy):
        if nearest:
            ix = min(src_w - 1, max(0, int(sx)))
            iy = min(src_h - 1, max(0, int(sy)))
            return float(rows[iy][ix])
        x0 = min(src_w - 1, max(0, int(sx)))
        y0 = min(src_h - 1, max(0, int(sy)))
        x1 = min(src_w - 1, x0 + 1)
        y1 = min(src_h - 1, y0 + 1)
        fx = sx - x0
        fy = sy - y0
        top = rows[y0][x0] * (1.0 - fx) + rows[y0][x1] * fx
        bot = rows[y1][x0] * (1.0 - fx) + rows[y1][x1] * fx
        return top * (1.0 - fy) + bot * fy

    if fit == "stretch":
        scale_x = src_w / target_w
        scale_y = src_h / target_h
        return [[sample((x + 0.5) * scale_x - 0.5, (y + 0.5) * scale_y - 0.5) for x in range(target_w)] for y in range(target_h)]

    if fit == "cover":
        scale = min(src_w / target_w, src_h / target_h)
        crop_w = target_w * scale
        crop_h = target_h * scale
        ox = (src_w - crop_w) / 2.0
        oy = (src_h - crop_h) / 2.0
        return [[sample(ox + (x + 0.5) * scale - 0.5, oy + (y + 0.5) * scale - 0.5) for x in range(target_w)] for y in range(target_h)]

    # contain: fit inside target box centered on a white background
    scale = min(target_w / src_w, target_h / src_h)
    draw_w = max(1, int(round(src_w * scale)))
    draw_h = max(1, int(round(src_h * scale)))
    off_x = (target_w - draw_w) // 2
    off_y = (target_h - draw_h) // 2
    out = [[255.0] * target_w for _ in range(target_h)]
    inv_x = src_w / draw_w
    inv_y = src_h / draw_h
    for y in range(draw_h):
        for x in range(draw_w):
            out[off_y + y][off_x + x] = sample((x + 0.5) * inv_x - 0.5, (y + 0.5) * inv_y - 0.5)
    return out


def auto_contrast(rows, clip_pct=0.02):
    """Stretch image contrast gently so low-contrast photos look crisp on 1-bit e-paper."""
    flat = sorted(int(max(0, min(255, round(v)))) for row in rows for v in row)
    if not flat:
        return rows
    n = len(flat)
    lo = flat[int(n * clip_pct)]
    hi = flat[min(n - 1, int(n * (1.0 - clip_pct)))]
    if hi <= lo + 8:
        return rows
    scale = 255.0 / (hi - lo)
    return [[max(0.0, min(255.0, (v - lo) * scale)) for v in row] for row in rows]


def otsu_threshold(rows):
    """Compute Otsu optimal global binarization threshold in [0, 255]."""
    hist = [0] * 256
    total = 0
    for row in rows:
        for v in row:
            hist[int(max(0, min(255, round(v))))] += 1
            total += 1
    if total == 0:
        return 128
    sum_all = sum(i * hist[i] for i in range(256))
    sum_b = 0.0
    w_b = 0
    best_var = -1.0
    best_t = 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best_var:
            best_var = between
            best_t = t
    return best_t


def sharpen_gray(rows, sharpness=50):
    """Apply 3x3 Unsharp Mask sharpening (0..100) before dithering for crisp e-paper edges."""
    if not sharpness or sharpness <= 0:
        return rows
    h = len(rows)
    w = len(rows[0]) if h else 0
    if w < 3 or h < 3:
        return rows
    gain = (max(0.0, min(100.0, float(sharpness))) / 100.0) * 1.4
    out = [[0.0] * w for _ in range(h)]
    for y in range(h):
        ym = y - 1 if y > 0 else 0
        yp = y + 1 if y + 1 < h else h - 1
        r_m, r_c, r_p = rows[ym], rows[y], rows[yp]
        out_row = out[y]
        for x in range(w):
            xm = x - 1 if x > 0 else 0
            xp = x + 1 if x + 1 < w else w - 1
            blur = (
                r_m[xm] + 2.0 * r_m[x] + r_m[xp]
                + 2.0 * r_c[xm] + 4.0 * r_c[x] + 2.0 * r_c[xp]
                + r_p[xm] + 2.0 * r_p[x] + r_p[xp]
            ) / 16.0
            c = r_c[x]
            v = c + (c - blur) * gain
            out_row[x] = 0.0 if v < 0.0 else (255.0 if v > 255.0 else v)
    return out


def binarize(rows, mode="atkinson", threshold=None, invert=False, sharpness=None):
    """Convert grayscale float grid (0=black, 255=white) to 1-bpp grid (1=black, 0=white)."""
    h = len(rows)
    w = len(rows[0])
    buf = [list(row) for row in rows]

    if mode in ("atkinson", "floyd", "bayer", "lineart"):
        buf = auto_contrast(buf, clip_pct=0.02 if mode != "lineart" else 0.01)

    eff_sharp = (50 if mode in ("atkinson", "floyd", "bayer") else 0) if sharpness is None else sharpness
    if eff_sharp > 0 and mode != "crisp":
        buf = sharpen_gray(buf, eff_sharp)

    if mode == "crisp":
        t = 128 if threshold is None else threshold
        grid = [[1 if buf[y][x] < t else 0 for x in range(w)] for y in range(h)]
    elif mode == "lineart":
        t = otsu_threshold(buf) if threshold is None else threshold
        grid = [[1 if buf[y][x] < t else 0 for x in range(w)] for y in range(h)]
    elif mode == "bayer":
        bayer = (
            (8, 136, 40, 168),
            (200, 72, 232, 104),
            (56, 184, 24, 152),
            (248, 120, 216, 88),
        )
        bias = (128 if threshold is None else threshold) - 128
        grid = [
            [1 if buf[y][x] < max(1, min(255, bayer[y & 3][x & 3] + bias)) else 0 for x in range(w)]
            for y in range(h)
        ]
    else:
        t = 128 if threshold is None else threshold
        grid = [[0] * w for _ in range(h)]
        for y in range(h):
            for x in range(w):
                old = buf[y][x]
                new = 0.0 if old < t else 255.0
                grid[y][x] = 1 if new == 0.0 else 0
                err = old - new
                if mode == "atkinson":
                    # Classic Atkinson dithering propagates 6/8 of error for airy e-paper highlights.
                    q = err / 8.0
                    for dx, dy in ((1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2)):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            buf[ny][nx] += q
                else:
                    # Floyd-Steinberg dithering
                    for dx, dy, factor in ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            buf[ny][nx] += err * factor

    if invert:
        grid = [[1 - cell for cell in row] for row in grid]
    return grid


def convert_image_to_1bpp(path, width, height, mode="atkinson", fit="contain", threshold=None, invert=False, sharpness=None):
    if not (1 <= width <= builder.SCREEN_WIDTH and 1 <= height <= builder.SCREEN_HEIGHT):
        raise builder.BuildError("target dimensions must fit inside 296x128")
    gray = load_grayscale(path)
    resized = resize_gray(gray, width, height, fit=fit, nearest=(mode == "crisp"))
    grid = binarize(resized, mode=mode, threshold=threshold, invert=invert, sharpness=sharpness)
    return grid, pack_1bpp(grid, width, height)


def render_compare_sheet(path, width, height, out_png, fit="contain", threshold=None, invert=False, sharpness=None):
    """Render a 2x2 side-by-side PNG comparing atkinson, floyd, bayer, and lineart."""
    gray = load_grayscale(path)
    resized = resize_gray(gray, width, height, fit=fit, nearest=False)
    modes = ("atkinson", "floyd", "bayer", "lineart")
    grids = [binarize(resized, mode=m, threshold=threshold, invert=invert, sharpness=sharpness) for m in modes]
    gap = 4
    total_w = width * 2 + gap
    total_h = height * 2 + gap
    sheet = [[180] * total_w for _ in range(total_h)]
    offsets = ((0, 0), (width + gap, 0), (0, height + gap), (width + gap, height + gap))
    for grid, (ox, oy) in zip(grids, offsets):
        for y in range(height):
            for x in range(width):
                sheet[oy + y][ox + x] = 0 if grid[y][x] else 255
    write_grayscale_png(sheet, out_png, scale=2)
    return out_png


def make_parser():
    parser = argparse.ArgumentParser(description="Convert an image to a Yunmo 1-bpp e-paper bitmap.")
    parser.add_argument("input", help="source image path (PNG/JPG/WebP with Pillow, or BMP/PGM/PPM/PBM)")
    parser.add_argument("--w", type=int, default=96, help="target width in px (1..296, default 96)")
    parser.add_argument("--h", type=int, default=96, help="target height in px (1..128, default 96)")
    parser.add_argument("--mode", choices=("atkinson", "floyd", "bayer", "lineart", "crisp"), default="atkinson")
    parser.add_argument("--fit", choices=("contain", "cover", "stretch"), default="contain")
    parser.add_argument("--threshold", type=int, help="optional 0-255 binarization threshold")
    parser.add_argument("--sharpen", type=int, default=None, help="pre-dither edge sharpness 0-100 (default 50 for dither modes, 0 for crisp)")
    parser.add_argument("--invert", action="store_true", help="invert black/white output")
    parser.add_argument("--out", help="save raw 1-bpp bitmap bytes to this path")
    parser.add_argument("--preview", help="save a 2x scaled PNG preview to this path")
    parser.add_argument("--compare", help="save a 2x2 comparison PNG (atkinson/floyd/bayer/lineart)")
    parser.add_argument("--upload", metavar="DEVICE_IP", help="upload directly to a Yunmo device")
    parser.add_argument("--device-dither", action="store_true",
                        help="send raw gray8 bytes so the Yunmo firmware performs dithering on-device")
    parser.add_argument("--name", help="asset name on device when using --upload (letters/digits/_/. only)")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--timeout", type=float, default=builder.DEFAULT_TIMEOUT)
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.threshold is not None and not 0 <= args.threshold <= 255:
        raise builder.BuildError("--threshold must be in [0, 255]")
    if args.sharpen is not None and not 0 <= args.sharpen <= 100:
        raise builder.BuildError("--sharpen must be in [0, 100]")
    if args.upload and not args.name:
        raise builder.BuildError("--upload requires --name ASSET_NAME")

    grid, raw = convert_image_to_1bpp(
        args.input, args.w, args.h, mode=args.mode, fit=args.fit,
        threshold=args.threshold, invert=args.invert, sharpness=args.sharpen
    )
    if args.out:
        with open(args.out, "wb") as handle:
            handle.write(raw)
        print(f"Wrote: {args.out} ({len(raw)} bytes, {args.w}x{args.h})")
    if args.preview:
        gray_out = [[0 if cell else 255 for cell in row] for row in grid]
        write_grayscale_png(gray_out, args.preview, scale=2)
        print(f"Preview: {args.preview}")
    if args.compare:
        render_compare_sheet(
            args.input, args.w, args.h, args.compare, fit=args.fit,
            threshold=args.threshold, invert=args.invert, sharpness=args.sharpen
        )
        print(f"Compare sheet: {args.compare}")
    if args.upload:
        client = builder.DeviceClient(args.upload, port=args.port, timeout=args.timeout)
        client.health()
        if args.device_dither:
            gray = load_grayscale(args.input)
            resized = resize_gray(gray, args.w, args.h, fit=args.fit, nearest=(args.mode == "crisp"))
            gray_bytes = bytes(int(max(0, min(255, round(v)))) for row in resized for v in row)
            dither_mode = "threshold" if args.mode in ("crisp", "lineart") else args.mode
            res = client.upload_gray8_image(
                args.name, gray_bytes, args.w, args.h,
                dither=dither_mode, threshold=args.threshold, invert=args.invert
            )
            print(f"Uploaded (device-dither={dither_mode}): {args.name} ({res.get('size')} bytes, {args.w}x{args.h}) -> {args.upload}")
        else:
            client.upload_image(args.name, raw)
            print(f"Uploaded: {args.name} ({len(raw)} bytes, {args.w}x{args.h}) -> {args.upload}")
    if not (args.out or args.preview or args.compare or args.upload):
        print(f"Converted: {args.w}x{args.h} ({len(raw)} bytes, mode={args.mode})")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (builder.BuildError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
