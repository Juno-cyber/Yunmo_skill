#!/usr/bin/env python3
"""Shared stdlib-only helpers for Yunmo 296x128 1-bpp e-paper rendering, PNG preview, and text sanitization."""

import math
import struct
import unicodedata
import zlib

SCREEN_WIDTH = 296
SCREEN_HEIGHT = 128

# Characters known to fail, drop silently, or look cramped in firmware u8g2 wqy gb2312 fonts.
UNSAFE_CHAR_REPLACEMENTS = {
    "\u00b7": "-",   # · middle dot (missing glyph in firmware wqy gb2312)
    "\u30fb": "-",   # ・ katakana middle dot (tiny & cramped)
    "\u2022": "-",   # • bullet
    "\u2014": "-",   # — em dash
    "\u2013": "-",   # – en dash
    "\u2015": "-",   # ― horizontal bar
    "\u2026": "...", # … ellipsis
    "\u00a0": " ",   # non-breaking space
    "\u200b": "",    # zero-width space
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",    # BOM
}

# Compact 5x7 uppercase/ASCII bitmap font for pure-stdlib PNG previews & crisp mini badges.
FONT_5X7 = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04),
    '"': (0x0A, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x00),
    "#": (0x0A, 0x1F, 0x0A, 0x0A, 0x1F, 0x0A, 0x00),
    "%": (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03),
    "&": (0x0C, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0D),
    "'": (0x04, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    "*": (0x00, 0x0A, 0x04, 0x1F, 0x04, 0x0A, 0x00),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    "/": (0x01, 0x02, 0x04, 0x04, 0x08, 0x10, 0x00),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F),
    "3": (0x1F, 0x02, 0x04, 0x06, 0x01, 0x11, 0x0E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00),
    ";": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x04, 0x08),
    "<": (0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02),
    "=": (0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00),
    ">": (0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08),
    "?": (0x0E, 0x11, 0x01, 0x06, 0x04, 0x00, 0x04),
    "@": (0x0E, 0x11, 0x17, 0x15, 0x17, 0x10, 0x0E),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "J": (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "[": (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E),
    "]": (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "~": (0x00, 0x00, 0x08, 0x15, 0x02, 0x00, 0x00),
}


def is_gb2312_safe(char):
    """Return True if char is printable ASCII or encodable in GB2312 (firmware wqy font)."""
    code = ord(char)
    if char in UNSAFE_CHAR_REPLACEMENTS:
        return False
    if 32 <= code <= 126:
        return True
    if char == "\t":
        return True
    # Reject emoji & symbol blocks outside typical CJK/GB2312 coverage.
    if code >= 0x1F000 or (0x2600 <= code <= 0x27BF):
        return False
    try:
        char.encode("gb2312")
        return True
    except UnicodeEncodeError:
        return False


def find_unsafe_glyphs(text):
    """Return sorted unique characters in text that may drop or render poorly on Yunmo."""
    bad = []
    seen = set()
    for ch in text:
        if not is_gb2312_safe(ch) and ch not in seen:
            seen.add(ch)
            bad.append(ch)
    return bad


def sanitize_text(text):
    """Replace or strip characters unsupported by firmware u8g2 wqy gb2312 fonts."""
    out = []
    for ch in text:
        if ch in UNSAFE_CHAR_REPLACEMENTS:
            out.append(UNSAFE_CHAR_REPLACEMENTS[ch])
        elif is_gb2312_safe(ch):
            out.append(ch)
        else:
            # Drop unrenderable emoji/symbols quietly instead of emitting tofu.
            continue
    cleaned = "".join(out)
    # Collapse repeated spaces created by stripped emoji.
    while "  " in cleaned:
        cleaned = cleaned.replace("  ", " ")
    return cleaned.strip()


def char_width_px(char, font_size):
    half = math.ceil(font_size / 2)
    return font_size if unicodedata.east_asian_width(char) in ("W", "F", "A") else half


def estimate_text_width(text, font_size):
    """Conservative width estimate matching quick_page_builder."""
    return sum(char_width_px(ch, font_size) for ch in text)


def truncate_text(text, font_size, max_width, suffix="..."):
    """Truncate text cleanly to fit within max_width pixels."""
    if estimate_text_width(text, font_size) <= max_width:
        return text
    suffix_w = estimate_text_width(suffix, font_size)
    budget = max(0, max_width - suffix_w)
    acc = []
    used = 0
    for ch in text:
        w = char_width_px(ch, font_size)
        if used + w > budget:
            break
        acc.append(ch)
        used += w
    result = "".join(acc).rstrip()
    return (result + suffix) if result else suffix[:1]


def wrap_text_lines(text, font_size, max_width, max_lines=3):
    """Wrap text into at most max_lines lines within max_width pixels."""
    lines = []
    current = []
    used = 0
    for ch in text:
        if ch == "\n":
            lines.append("".join(current).strip())
            current, used = [], 0
            continue
        w = char_width_px(ch, font_size)
        if current and used + w > max_width:
            lines.append("".join(current).strip())
            current = [] if ch == " " else [ch]
            used = 0 if ch == " " else w
        else:
            current.append(ch)
            used += w
    if current:
        lines.append("".join(current).strip())
    lines = [ln for ln in lines if ln]
    if not lines:
        return [""]
    if len(lines) > max_lines:
        kept = lines[: max_lines - 1]
        tail = "".join(lines[max_lines - 1 :])
        kept.append(truncate_text(tail, font_size, max_width))
        return kept
    return lines


def pack_1bpp(grid, width, height):
    """Pack a height x width boolean/0-1 grid (1=black, 0=white) to firmware 1-bpp MSB-first bytes."""
    row_bytes = (width + 7) // 8
    out = bytearray(row_bytes * height)
    for y in range(height):
        row = grid[y]
        base = y * row_bytes
        for x in range(width):
            if row[x]:
                out[base + (x >> 3)] |= 1 << (7 - (x & 7))
    return bytes(out)


def unpack_1bpp(data, width, height):
    """Unpack firmware 1-bpp MSB-first bytes into a height x width list of 0/1 ints."""
    row_bytes = (width + 7) // 8
    expected = row_bytes * height
    if len(data) != expected:
        raise ValueError(f"1-bpp bitmap size mismatch: expected {expected} bytes, got {len(data)}")
    grid = []
    for y in range(height):
        base = y * row_bytes
        row = [0] * width
        for x in range(width):
            if data[base + (x >> 3)] & (1 << (7 - (x & 7))):
                row[x] = 1
        grid.append(row)
    return grid


def write_grayscale_png(gray_rows, path, scale=1):
    """Write an 8-bit grayscale PNG using only Python stdlib (zlib + struct)."""
    src_h = len(gray_rows)
    src_w = len(gray_rows[0]) if src_h else 0
    if src_w <= 0 or src_h <= 0:
        raise ValueError("image dimensions must be positive")
    scale = max(1, int(scale))
    width = src_w * scale
    height = src_h * scale

    raw = bytearray()
    for y in range(src_h):
        src_row = gray_rows[y]
        if scale == 1:
            row_bytes = bytes(src_row)
        else:
            row_bytes = bytes(val for val in src_row for _ in range(scale))
        for _ in range(scale):
            raw.append(0)  # PNG filter type 0 (None)
            raw.extend(row_bytes)

    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png.extend(chunk(b"IHDR", ihdr))
    png.extend(chunk(b"IDAT", zlib.compress(bytes(raw), level=6)))
    png.extend(chunk(b"IEND", b""))
    with open(path, "wb") as handle:
        handle.write(png)


class MonoCanvas:
    """Lightweight stdlib 1-bpp drawing surface (1=black, 0=white) for Yunmo e-paper assets."""

    def __init__(self, width=SCREEN_WIDTH, height=SCREEN_HEIGHT):
        self.width = int(width)
        self.height = int(height)
        self.grid = [[0] * self.width for _ in range(self.height)]

    def set_pixel(self, x, y, value=1):
        ix, iy = int(x), int(y)
        if 0 <= ix < self.width and 0 <= iy < self.height:
            self.grid[iy][ix] = 1 if value else 0

    def get_pixel(self, x, y):
        ix, iy = int(x), int(y)
        if 0 <= ix < self.width and 0 <= iy < self.height:
            return self.grid[iy][ix]
        return 0

    def fill_rect(self, x, y, w, h, value=1):
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(self.width, int(x + w))
        y1 = min(self.height, int(y + h))
        v = 1 if value else 0
        for py in range(y0, y1):
            row = self.grid[py]
            for px in range(x0, x1):
                row[px] = v

    def draw_rect(self, x, y, w, h, thickness=1, value=1):
        for t in range(max(1, int(thickness))):
            self.fill_rect(x + t, y + t, w - 2 * t, 1, value)
            self.fill_rect(x + t, y + h - 1 - t, w - 2 * t, 1, value)
            self.fill_rect(x + t, y + t, 1, h - 2 * t, value)
            self.fill_rect(x + w - 1 - t, y + t, 1, h - 2 * t, value)

    def draw_rounded_rect(self, x, y, w, h, radius=4, filled=False, value=1, shadow=False):
        """Draw a crisp 1-bit rounded card, optionally with a classic Macintosh-style drop shadow."""
        x, y, w, h = int(x), int(y), int(w), int(h)
        r = max(0, min(int(radius), w // 2, h // 2))
        if shadow:
            self.draw_rounded_rect(x + 2, y + 2, w, h, radius=r, filled=True, value=1, shadow=False)
            self.draw_rounded_rect(x, y, w, h, radius=r, filled=True, value=0, shadow=False)
        for py in range(h):
            for px in range(w):
                dx = 0
                dy = 0
                if px < r:
                    dx = r - px
                elif px >= w - r:
                    dx = px - (w - 1 - r)
                if py < r:
                    dy = r - py
                elif py >= h - r:
                    dy = py - (h - 1 - r)
                if dx and dy:
                    dist2 = dx * dx + dy * dy
                    if dist2 > r * r + r:
                        continue
                    on_edge = dist2 >= (r - 1) * (r - 1)
                else:
                    on_edge = px == 0 or px == w - 1 or py == 0 or py == h - 1
                if filled or on_edge:
                    self.set_pixel(x + px, y + py, value)

    def draw_stipple_rect(self, x, y, w, h, step=2, offset=0):
        """Draw a light 1-bit halftone/dither pattern fill (great for subtle headers & bars)."""
        for py in range(int(y), int(y + h)):
            for px in range(int(x), int(x + w)):
                if ((px + py + offset) % step) == 0 and ((px % step) == 0 or (py % step) == 0):
                    self.set_pixel(px, py, 1)

    def draw_bayer_rect(self, x, y, w, h, shade=1):
        """Draw a 5-level Bayer 4x4 ordered halftone fill (shade: 0=white, 1=25%, 2=50%, 3=75%, 4=black)."""
        shade = max(0, min(4, int(shade)))
        if shade == 0:
            self.fill_rect(x, y, w, h, 0)
            return
        if shade >= 4:
            self.fill_rect(x, y, w, h, 1)
            return
        bayer = (
            (0, 8, 2, 10),
            (12, 4, 14, 6),
            (3, 11, 1, 9),
            (15, 7, 13, 5),
        )
        cutoff = shade * 4
        for py in range(int(y), int(y + h)):
            row = bayer[py & 3]
            for px in range(int(x), int(x + w)):
                self.set_pixel(px, py, 1 if row[px & 3] < cutoff else 0)

    def draw_line(self, x1, y1, x2, y2, width=1, value=1):
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        dx = abs(x2 - x1)
        dy = -abs(y2 - y1)
        sx = 1 if x1 < x2 else -1
        sy = 1 if y1 < y2 else -1
        err = dx + dy
        radius = max(0, (int(width) - 1) // 2)
        while True:
            if radius == 0:
                self.set_pixel(x1, y1, value)
            else:
                self.fill_rect(x1 - radius, y1 - radius, width, width, value)
            if x1 == x2 and y1 == y2:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x1 += sx
            if e2 <= dx:
                err += dx
                y1 += sy

    def draw_circle(self, cx, cy, r, filled=False, value=1):
        cx, cy, r = int(cx), int(cy), int(r)
        for py in range(-r, r + 1):
            for px in range(-r, r + 1):
                d2 = px * px + py * py
                if filled:
                    if d2 <= r * r:
                        self.set_pixel(cx + px, cy + py, value)
                else:
                    if (r - 1) * (r - 1) <= d2 <= r * r:
                        self.set_pixel(cx + px, cy + py, value)

    def blit_1bpp(self, data, width, height, dest_x, dest_y, invert=False):
        grid = unpack_1bpp(data, width, height)
        for py in range(height):
            for px in range(width):
                bit = grid[py][px]
                if invert:
                    bit = 1 - bit
                if bit:
                    self.set_pixel(dest_x + px, dest_y + py, 1)

    def draw_ascii(self, text, x, y, scale=1, value=1, spacing=1):
        """Render crisp 5x7 ASCII text (uppercase/digits/symbols) at integer scale."""
        cx = int(x)
        cy = int(y)
        scale = max(1, int(scale))
        for ch in text.upper():
            glyph = FONT_5X7.get(ch)
            if glyph is None:
                glyph = FONT_5X7["?"]
            for row_idx, bits in enumerate(glyph):
                for col_idx in range(5):
                    if bits & (1 << (4 - col_idx)):
                        self.fill_rect(cx + col_idx * scale, cy + row_idx * scale, scale, scale, value)
            cx += (5 + spacing) * scale
        return cx

    def draw_big_digits(self, text, x, y, scale=4, value=1):
        """Render bold rounded-feel large digits/units (e.g. '42', '26C', '98%') via scaled 5x7 + smoothing."""
        return self.draw_ascii(text, x, y, scale=scale, value=value, spacing=1)

    def draw_pill_badge_ascii(self, label, x, y, scale=1, pad_x=6, pad_y=3):
        """Draw a black rounded pill badge with crisp white ASCII label."""
        text_w = len(label) * (5 + 1) * scale - scale if label else 0
        text_h = 7 * scale
        bw = text_w + pad_x * 2
        bh = text_h + pad_y * 2
        self.draw_rounded_rect(x, y, bw, bh, radius=min(4, bh // 2), filled=True, value=1)
        self.draw_ascii(label, x + pad_x, y + pad_y, scale=scale, value=0)
        return bw, bh

    def to_1bpp(self):
        return pack_1bpp(self.grid, self.width, self.height)

    def to_gray_rows(self):
        return [[0 if cell else 255 for cell in row] for row in self.grid]

    def save_preview_png(self, path, scale=2):
        write_grayscale_png(self.to_gray_rows(), path, scale=scale)
