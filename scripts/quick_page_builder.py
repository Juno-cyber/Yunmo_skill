#!/usr/bin/env python3
"""Build Yunmo e-paper canvas/custom pages from a small validated DSL."""

import argparse
import http.client
import ipaddress
import json
import math
import os
import shlex
import socket
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from epaper_utils import (
    MonoCanvas,
    find_unsafe_glyphs,
    sanitize_text,
    write_grayscale_png,
)
from pixel_art_generator import ARTISTS, to_bitmap

SCREEN_WIDTH = 296
SCREEN_HEIGHT = 128
MAX_ELEMENTS = 30
MAX_COMMANDS = 64
MAX_LAYOUT_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 20.0  # Firmware can wait 15 seconds for a queued MCP result.
VALID_HOST_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:_[]")


class BuildError(RuntimeError):
    """A validation, transport, or device error that must fail the build."""


class AmbiguousMutationError(BuildError):
    """The request may have executed: inspect state before another write."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keep a LAN device from redirecting requests outside the validated target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


DEVICE_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


RFC1918_V4 = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
ULA_V6 = ipaddress.ip_network("fc00::/7")


def is_trusted_address(address):
    if address.is_loopback or address.is_link_local:
        return True
    if address.version == 4:
        return any(address in network for network in RFC1918_V4)
    return address in ULA_V6


def normalize_host(value, allow_public=False):
    """Return a URL-safe LAN host without accepting paths or user-info."""
    host = value.strip()
    if not host or len(host) > 253:
        raise BuildError("device host is empty or too long")
    if "://" in host or "/" in host or "@" in host or any(c not in VALID_HOST_CHARS for c in host):
        raise BuildError("device must be an IP/hostname, not a URL or path")

    raw_host = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        literal = ipaddress.ip_address(raw_host)
    except ValueError:
        literal = None
        labels = raw_host.rstrip(".").split(".")
        if any(not label or len(label) > 63 or label.startswith("-") or label.endswith("-") for label in labels):
            raise BuildError("invalid device hostname")

    if literal is not None and not allow_public:
        if not is_trusted_address(literal):
            raise BuildError("refusing a public device address; this skill is LAN-only")
    if literal is not None and literal.version == 6 and not host.startswith("["):
        host = f"[{host}]"
    return host


class DeviceClient:
    def __init__(self, host, port=8080, timeout=DEFAULT_TIMEOUT, allow_public=False):
        normalized = normalize_host(host, allow_public=allow_public)
        if not 1 <= port <= 65535:
            raise BuildError("port must be between 1 and 65535")
        if timeout <= 0 or timeout > 120:
            raise BuildError("timeout must be in (0, 120] seconds")
        raw_host = normalized[1:-1] if normalized.startswith("[") else normalized
        try:
            literal = ipaddress.ip_address(raw_host)
        except ValueError:
            try:
                resolved = socket.getaddrinfo(raw_host, port, type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                raise BuildError(f"cannot resolve device hostname: {exc}") from exc
            addresses = []
            for family, _, _, _, sockaddr in resolved:
                address = ipaddress.ip_address(sockaddr[0])
                if address not in addresses:
                    addresses.append(address)
            if not addresses:
                raise BuildError("device hostname resolved to no address")
            if not allow_public and any(not is_trusted_address(address) for address in addresses):
                raise BuildError("device hostname resolves outside the trusted LAN")
            addresses.sort(key=lambda address: address.version != 4)
            literal = addresses[0]
        self.host = f"[{literal}]" if literal.version == 6 else str(literal)
        self.base_url = f"http://{self.host}:{port}"
        self.timeout = timeout

    @staticmethod
    def _read_limited(response):
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise AmbiguousMutationError("device response exceeds 1 MiB; outcome unknown")
        return raw

    def call(self, tool, args):
        payload = json.dumps({"tool": tool, "args": args}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > 4095:
            raise BuildError("tool request exceeds firmware's 4095-byte receive buffer")
        request = urllib.request.Request(
            self.base_url + "/api/call",
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with DEVICE_OPENER.open(request, timeout=self.timeout) as response:
                raw = self._read_limited(response)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise AmbiguousMutationError(f"device request outcome unknown: {exc}; inspect state before retrying") from exc

        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AmbiguousMutationError("device returned invalid JSON; inspect state before retrying") from exc
        return self._unwrap_response(data)

    def http_json(self, path, body=None):
        """Small direct HTTP configuration/preview endpoints, without retries."""
        if path not in ("/api/home_page", "/api/device_name", "/api/websocket_url",
                        "/api/voice_config", "/api/agent", "/api/diagnostics",
                        "/api/a2a_result") and not (
                path.startswith("/api/page_layout?page=") and path.split("=")[-1] in map(str, range(1, 16))):
            raise BuildError("unsupported HTTP configuration/preview path")
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base_url + path, data=payload,
                                         headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with DEVICE_OPENER.open(request, timeout=self.timeout) as response:
                data = json.loads(self._read_limited(response).decode("utf-8"))
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
            error = AmbiguousMutationError if body is not None else BuildError
            raise error(f"HTTP request failed: {exc}") from exc
        return self._unwrap_response(data)

    def health(self):
        try:
            with DEVICE_OPENER.open(self.base_url + "/", timeout=self.timeout) as response:
                raw = self._read_limited(response)
            data = json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BuildError(f"device identity check failed: {exc}") from exc
        if not isinstance(data, dict) or data.get("status") != "ok" or not isinstance(data.get("board"), str) or not data["board"]:
            raise BuildError("target is not an identifiable Yunmo device")
        return data

    @staticmethod
    def _unwrap_response(data):
        if not isinstance(data, dict):
            raise AmbiguousMutationError("device returned a non-object response")
        if data.get("error"):
            if any(word in str(data["error"]).lower() for word in ("timeout", "cannot track response")):
                raise AmbiguousMutationError(f"device error: {data['error']}; inspect state before retrying")
            raise BuildError(f"device error: {data['error']}")

        result = data.get("result")
        if "result" in data and not isinstance(result, dict):
            raise AmbiguousMutationError("device returned a malformed result")
        if isinstance(result, dict):
            if result.get("isError"):
                content = result.get("content") or []
                message = content[0].get("text") if content and isinstance(content[0], dict) else "unknown error"
                raise BuildError(f"device tool error: {message}")
            content = result.get("content")
            found_text = False
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        found_text = True
                        value = item.get("text", "")
                        if not isinstance(value, str):
                            raise AmbiguousMutationError("device tool returned a non-string text result")
                        try:
                            data = json.loads(value)
                        except json.JSONDecodeError:
                            raise AmbiguousMutationError(f"device tool returned non-JSON: {value[:200]}")
                        break
            if not found_text:
                raise AmbiguousMutationError("device tool returned no text result")

        if not isinstance(data, (dict, list)):
            raise AmbiguousMutationError("device tool returned neither an object nor an array")

        if isinstance(data, dict) and data.get("error"):
            raise BuildError(f"device error: {data['error']}")
        if isinstance(data, dict) and data.get("status") not in (None, "success", "ok"):
            raise BuildError(f"device returned unsuccessful status: {data.get('status')}")
        return data

    def list_images(self):
        try:
            with DEVICE_OPENER.open(self.base_url + "/api/canvas_image", timeout=self.timeout) as response:
                raw = self._read_limited(response)
            data = json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BuildError(f"cannot list device images: {exc}") from exc
        if not isinstance(data, list):
            raise BuildError("image list response is not an array")
        return data

    def upload_image(self, name, bitmap):
        if not valid_image_name(name):
            raise BuildError("image name must be a safe basename of at most 64 characters")
        query = urllib.parse.urlencode({"name": name})
        request = urllib.request.Request(
            self.base_url + "/api/canvas_image?" + query,
            data=bitmap,
            headers={"Content-Type": "application/octet-stream"},
            method="POST",
        )
        try:
            with DEVICE_OPENER.open(request, timeout=self.timeout) as response:
                raw = self._read_limited(response)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise BuildError(f"image upload failed: {exc}") from exc
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BuildError("image upload returned invalid JSON") from exc
        if not isinstance(result, dict) or result.get("error") or result.get("status") not in ("success", "ok"):
            raise BuildError(f"image upload was not successful: {result}")

    def upload_gray8_image(self, name, gray_bytes, width, height, dither="atkinson", threshold=None, invert=False):
        """Upload raw 8-bit grayscale bytes (w*h) for on-device dithering to 1-bpp."""
        if not valid_image_name(name):
            raise BuildError("image name must be a safe basename of at most 64 characters")
        params = {
            "name": name,
            "format": "gray8",
            "w": int(width),
            "h": int(height),
            "dither": dither,
        }
        if threshold is not None:
            params["threshold"] = int(threshold)
        if invert:
            params["invert"] = "1"
        query = urllib.parse.urlencode(params)
        request = urllib.request.Request(
            self.base_url + "/api/canvas_image?" + query,
            data=gray_bytes,
            headers={"Content-Type": "application/octet-stream"},
            method="POST",
        )
        try:
            with DEVICE_OPENER.open(request, timeout=self.timeout) as response:
                raw = self._read_limited(response)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise BuildError(f"gray8 image upload failed: {exc}") from exc
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BuildError("gray8 image upload returned invalid JSON") from exc
        if not isinstance(result, dict) or result.get("error") or result.get("status") not in ("success", "ok"):
            raise BuildError(f"gray8 image upload was not successful: {result}")
        return result


def parse_value(value):
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    try:
        return int(value)
    except ValueError:
        return value


def parse_kv(text, line_number=None):
    """Parse key=value tokens once, preserving whitespace inside quoted values."""
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        where = f"line {line_number}: " if line_number else ""
        raise BuildError(where + str(exc)) from exc
    values = {}
    for token in tokens:
        if "=" not in token:
            where = f"line {line_number}: " if line_number else ""
            raise BuildError(where + f"expected key=value, got {token!r}")
        key, value = token.split("=", 1)
        if not key or key in values:
            where = f"line {line_number}: " if line_number else ""
            raise BuildError(where + f"invalid or duplicate key {key!r}")
        values[key] = value if key in {"id", "text", "name", "art", "align", "dynamic_type"} else parse_value(value)
    return values


def _require(args, required, line_number):
    missing = sorted(required - args.keys())
    if missing:
        raise BuildError(f"line {line_number}: missing {', '.join(missing)}")


def _allow_only(args, allowed, line_number):
    unknown = sorted(args.keys() - allowed)
    if unknown:
        raise BuildError(f"line {line_number}: unknown parameter(s): {', '.join(unknown)}")


def _integer_in(args, key, low, high, line_number):
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise BuildError(f"line {line_number}: {key} must be an integer in [{low}, {high}]")


def estimate_text_width(text, font_size):
    """Conservative width estimate for the two bitmap fonts."""
    half = math.ceil(font_size / 2)
    return sum(font_size if unicodedata.east_asian_width(char) in ("W", "F", "A") else half for char in text)


def valid_image_name(name):
    safe = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_."
    return (
        isinstance(name, str)
        and 0 < len(name) <= 64
        and not name.startswith(".")
        and ".." not in name
        and not name.lower().endswith(".json")  # LittleFS page registry/layout files
        and all(char in safe for char in name)
    )


def validate_element(command, args, line_number):
    common = {"id", "refresh"}
    schemas = {
        "text": ({"id", "text", "x", "y"}, common | {"text", "x", "y", "font_size", "align", "max_width", "dynamic", "dynamic_type"}),
        "rect": ({"id", "x", "y", "w", "h"}, common | {"x", "y", "w", "h", "filled"}),
        "line": ({"id", "x1", "y1", "x2", "y2"}, common | {"x", "y", "x1", "y1", "x2", "y2", "width"}),
        "image": ({"id", "name", "x", "y", "w", "h"}, common | {"name", "x", "y", "w", "h"}),
        "pixart": ({"id", "art", "x", "y"}, common | {"art", "x", "y", "w", "h"}),
    }
    required, allowed = schemas[command]
    _require(args, required, line_number)
    _allow_only(args, allowed, line_number)

    element_id = args["id"]
    safe_name_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    if not isinstance(element_id, str) or not element_id or len(element_id) > 48 or any(c not in safe_name_chars for c in element_id):
        raise BuildError(f"line {line_number}: id may contain only letters, digits, '_' and '-' (max 48)")
    if "refresh" in args and not isinstance(args["refresh"], bool):
        raise BuildError(f"line {line_number}: refresh must be true or false")

    if command in ("text", "rect", "image", "pixart"):
        _integer_in(args, "x", 0, SCREEN_WIDTH - 1, line_number)
        _integer_in(args, "y", 0, SCREEN_HEIGHT - 1, line_number)
    if command == "text":
        if not isinstance(args["text"], str) or not args["text"]:
            raise BuildError(f"line {line_number}: text must be non-empty")
        if len(args["text"].encode("utf-8")) > 1024 or any(ord(char) < 32 and char not in "\t" for char in args["text"]):
            raise BuildError(f"line {line_number}: text is too large or contains control characters")
        font_size = args.get("font_size", 16)
        allowed_fonts = (12, 14, 16, 56) if args.get("dynamic_type") == "clock" else (12, 14, 16)
        if font_size not in allowed_fonts:
            raise BuildError(f"line {line_number}: font_size must be 12, 14 or 16 (clock dynamics also support 56)")
        if args.get("align", "left") not in ("left", "center", "right"):
            raise BuildError(f"line {line_number}: align must be left, center or right")
        if "max_width" in args:
            _integer_in(args, "max_width", 1, SCREEN_WIDTH, line_number)
        if "dynamic" in args and not isinstance(args["dynamic"], bool):
            raise BuildError(f"line {line_number}: dynamic must be true or false")
        if "dynamic_type" in args and args["dynamic_type"] not in ("clock", "date"):
            raise BuildError(f"line {line_number}: unsupported dynamic_type")

        text_width = estimate_text_width(args["text"], font_size)
        max_width = args.get("max_width", 276)
        line_width = min(text_width, max_width)
        align = args.get("align", "left")
        if align == "left":
            left = args["x"]
        elif align == "center":
            left = args["x"] + (max_width - line_width) / 2
        else:
            left = args["x"] + max_width - line_width
        if left < 0 or left + line_width > SCREEN_WIDTH:
            hint = ""
            if align == "center" and args["x"] > 30:
                hint = " (hint: align=center centers within [x, x+max_width]; for full-screen center use x=10 max_width=276, not x=148)"
            raise BuildError(f"line {line_number}: estimated text position exceeds the 296px width{hint}")
        line_count = max(1, math.ceil(text_width / max_width))
        if args["y"] + line_count * (font_size + 2) > SCREEN_HEIGHT:
            raise BuildError(f"line {line_number}: estimated wrapped text exceeds the 128px height")
    elif command in ("rect", "image", "pixart"):
        width = args.get("w", 24 if command == "pixart" else None)
        height = args.get("h", 24 if command == "pixart" else None)
        if isinstance(width, bool) or not isinstance(width, int) or width <= 0:
            raise BuildError(f"line {line_number}: w must be a positive integer")
        if isinstance(height, bool) or not isinstance(height, int) or height <= 0:
            raise BuildError(f"line {line_number}: h must be a positive integer")
        if args["x"] + width > SCREEN_WIDTH or args["y"] + height > SCREEN_HEIGHT:
            raise BuildError(f"line {line_number}: element exceeds the 296x128 screen")
        if command == "rect" and "filled" in args and not isinstance(args["filled"], bool):
            raise BuildError(f"line {line_number}: filled must be true or false")
        if command == "image":
            name = args["name"]
            if not valid_image_name(name):
                raise BuildError(f"line {line_number}: image name must be a safe basename of at most 64 characters")
        if command == "pixart" and args["art"] not in ARTISTS:
            raise BuildError(f"line {line_number}: unknown pixel art {args['art']!r}")
        if command == "pixart" and (width != 24 or height != 24):
            raise BuildError(f"line {line_number}: built-in pixel art is 24x24; w/h do not scale bitmaps")
    elif command == "line":
        for key, high in (("x1", 295), ("x2", 295), ("y1", 127), ("y2", 127)):
            _integer_in(args, key, 0, high, line_number)
        for key, endpoint, high in (("x", "x1", 295), ("y", "y1", 127)):
            if key in args:
                _integer_in(args, key, 0, high, line_number)
                if args[key] != args[endpoint]:
                    raise BuildError(
                        f"line {line_number}: compatibility field {key} must equal {endpoint}"
                    )
        if "width" in args:
            _integer_in(args, "width", 1, 16, line_number)
        if args["x1"] == args["x2"] and args["y1"] == args["y2"]:
            raise BuildError(f"line {line_number}: line endpoints must be different")


def element_bounds(command, args):
    """Return estimated (x1, y1, x2, y2) pixel bounding box for overlap checks and previews."""
    if command == "text":
        font_size = args.get("font_size", 16)
        sample_text = args["text"]
        if args.get("dynamic_type") == "clock":
            sample_text = "00:00"
        elif args.get("dynamic_type") == "date":
            sample_text = "2026-12-07 周一"
        text_width = estimate_text_width(sample_text, font_size)
        max_width = args.get("max_width", 276)
        line_width = min(text_width, max_width)
        align = args.get("align", "left")
        if align == "left":
            left = args["x"]
        elif align == "center":
            left = args["x"] + (max_width - line_width) / 2
        else:
            left = args["x"] + max_width - line_width
        line_count = max(1, math.ceil(text_width / max_width))
        height = font_size if line_count == 1 else line_count * (font_size + 2) - 2
        return (int(left), int(args["y"]), int(math.ceil(left + line_width)), int(args["y"] + height))
    if command in ("rect", "image", "pixart"):
        w = args.get("w", 24 if command == "pixart" else 0)
        h = args.get("h", 24 if command == "pixart" else 0)
        return (int(args["x"]), int(args["y"]), int(args["x"] + w), int(args["y"] + h))
    if command == "line":
        w = max(1, int(args.get("width", 1)))
        x1, x2 = sorted((int(args["x1"]), int(args["x2"])))
        y1, y2 = sorted((int(args["y1"]), int(args["y2"])))
        return (x1, y1, max(x2 + 1, x1 + w), max(y2 + 1, y1 + w))
    return None


def _boxes_overlap(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _box_contains(outer, inner, pad=1):
    return (
        outer[0] + pad <= inner[0]
        and outer[1] + pad <= inner[1]
        and outer[2] - pad >= inner[2]
        and outer[3] - pad >= inner[3]
    )


def analyze_layout_warnings(commands):
    """Return high-signal layout warnings: element overlaps and firmware-unsafe glyphs."""
    warnings = []
    items = []
    for command, args, line_number in commands:
        if command in ("clear", "refresh", "switch"):
            continue
        if command == "text" and not args.get("dynamic_type"):
            bad = find_unsafe_glyphs(args["text"])
            if bad:
                rendered = ", ".join(repr(ch) for ch in bad[:6])
                warnings.append(
                    f"line {line_number} ({args['id']}): firmware wqy gb2312 font may drop/garble {rendered}; "
                    f"use ASCII '-' or pass --sanitize"
                )
        box = element_bounds(command, args)
        if box is not None:
            items.append((command, args, line_number, box))

    for i in range(len(items)):
        cmd_a, args_a, line_a, box_a = items[i]
        for j in range(i + 1, len(items)):
            cmd_b, args_b, line_b, box_b = items[j]
            if not _boxes_overlap(box_a, box_b):
                continue
            # Hollow card borders intentionally enclose interior elements.
            if cmd_a == "rect" and not args_a.get("filled", False) and _box_contains(box_a, box_b):
                continue
            if cmd_b == "rect" and not args_b.get("filled", False) and _box_contains(box_b, box_a):
                continue
            # Stacked progress bar: filled rect inside hollow rect of same/enclosing bounds is valid.
            if cmd_a == "rect" and cmd_b == "rect" and (args_a.get("filled", False) != args_b.get("filled", False)):
                outer, inner = (box_b, box_a) if args_a.get("filled", False) else (box_a, box_b)
                if outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]:
                    continue
            # Full-canvas or large background artwork intentionally hosts overlaid native elements.
            if cmd_a == "image" and (box_a[2] - box_a[0]) >= 200 and (box_a[3] - box_a[1]) >= 90 and _box_contains(box_a, box_b, pad=0):
                continue
            if cmd_b == "image" and (box_b[2] - box_b[0]) >= 200 and (box_b[3] - box_b[1]) >= 90 and _box_contains(box_b, box_a, pad=0):
                continue
            suggest_y = box_a[3] + 4
            warnings.append(
                f"overlap: {args_a['id']} (line {line_a}, {box_a}) intersects {args_b['id']} (line {line_b}, {box_b})"
                + (f"; try moving {args_b['id']} to y>={suggest_y}" if suggest_y < SCREEN_HEIGHT - 12 else "")
            )
    return warnings


def render_layout_preview(commands, path, scale=2, asset_dir=None):
    """Render an offline 296x128 preview PNG using only stdlib (for visual inspection before pushing)."""
    canvas = MonoCanvas(SCREEN_WIDTH, SCREEN_HEIGHT)
    # Build a grayscale layer (255=white, 215=subtle guide, 175=text cell fill, 0=black ink)
    gray = [[255] * SCREEN_WIDTH for _ in range(SCREEN_HEIGHT)]

    def mark_gray(x, y, val):
        if 0 <= x < SCREEN_WIDTH and 0 <= y < SCREEN_HEIGHT:
            gray[y][x] = min(gray[y][x], val)

    # Outer frame border guide
    for x in range(SCREEN_WIDTH):
        mark_gray(x, 0, 200)
        mark_gray(x, SCREEN_HEIGHT - 1, 200)
    for y in range(SCREEN_HEIGHT):
        mark_gray(0, y, 200)
        mark_gray(SCREEN_WIDTH - 1, y, 200)

    for command, args, _ in commands:
        if command in ("clear", "refresh", "switch"):
            continue
        if command == "rect":
            if args.get("filled", False):
                canvas.fill_rect(args["x"], args["y"], args["w"], args["h"], 1)
            else:
                canvas.draw_rect(args["x"], args["y"], args["w"], args["h"], thickness=1, value=1)
        elif command == "line":
            canvas.draw_line(args["x1"], args["y1"], args["x2"], args["y2"], width=args.get("width", 1), value=1)
        elif command == "pixart":
            canvas.blit_1bpp(to_bitmap(ARTISTS[args["art"]]()), 24, 24, args["x"], args["y"])
        elif command == "image":
            x, y, w, h = args["x"], args["y"], args["w"], args["h"]
            loaded = False
            if asset_dir:
                for candidate in (args["name"], args["name"] + ".bin"):
                    full = os.path.join(asset_dir, candidate)
                    if os.path.isfile(full):
                        with open(full, "rb") as asset_file:
                            raw = asset_file.read()
                        if len(raw) == ((w + 7) // 8) * h:
                            canvas.blit_1bpp(raw, w, h, x, y)
                            loaded = True
                            break
            if not loaded:
                for py in range(y, min(SCREEN_HEIGHT, y + h)):
                    for px in range(x, min(SCREEN_WIDTH, x + w)):
                        if px in (x, x + w - 1) or py in (y, y + h - 1) or ((px + py) % 6 == 0):
                            mark_gray(px, py, 160)
                canvas.draw_ascii(args["name"][:10], x + 3, y + 3, scale=1, value=1)
        elif command == "text":
            box = element_bounds(command, args)
            font_size = args.get("font_size", 16)
            sample = args["text"]
            if args.get("dynamic_type") == "clock":
                sample = "08:30"
            elif args.get("dynamic_type") == "date":
                sample = "2026-12-07"
            # Subtle bounding box tint so alignment & spacing are obvious
            for py in range(max(0, box[1]), min(SCREEN_HEIGHT, box[3])):
                for px in range(max(0, box[0]), min(SCREEN_WIDTH, box[2])):
                    mark_gray(px, py, 232)
            if args.get("dynamic_type") == "clock" and font_size == 56:
                clock_w = len(sample) * 6 * 4 - 4
                cx_clk = box[0] + max(0, (box[2] - box[0] - clock_w) // 2)
                canvas.draw_big_digits(sample, cx_clk, box[1] + 12, scale=4, value=1)
            else:
                cx, cy = box[0], box[1]
                max_x = min(SCREEN_WIDTH, box[0] + args.get("max_width", 276))
                for ch in sample:
                    cw = font_size if unicodedata.east_asian_width(ch) in ("W", "F", "A") else math.ceil(font_size / 2)
                    if cx + cw > max_x:
                        cx = box[0]
                        cy += font_size + 2
                    if cy + font_size > SCREEN_HEIGHT:
                        break
                    if ord(ch) < 128 and ch.upper() in FONT_5X7_PREVIEW:
                        scale_c = 2 if font_size >= 16 else 1
                        y_off = max(0, (font_size - 7 * scale_c) // 2)
                        canvas.draw_ascii(ch, cx, cy + y_off, scale=scale_c, value=1)
                    elif ord(ch) >= 128:
                        # Clean glyph block representing a Chinese character footprint
                        pad = 2 if font_size >= 14 else 1
                        canvas.draw_rect(cx + pad, cy + pad, max(4, cw - 2 * pad), max(4, font_size - 2 * pad), 1, 1)
                        canvas.draw_line(cx + pad + 2, cy + font_size // 2, cx + cw - pad - 3, cy + font_size // 2, 1, 1)
                    cx += cw

    # Composite black ink from MonoCanvas onto grayscale preview
    for y in range(SCREEN_HEIGHT):
        row = canvas.grid[y]
        g_row = gray[y]
        for x in range(SCREEN_WIDTH):
            if row[x]:
                g_row[x] = 0
    write_grayscale_png(gray, path, scale=scale)


from epaper_utils import FONT_5X7 as FONT_5X7_PREVIEW


def parse_layout(layout_text, page, sanitize=False):
    if not 2 <= page <= 15:
        raise BuildError("page must be an existing custom page from 2 to 15; chat page 1 is read-only")
    commands = []
    element_ids = set()
    seen_element = False
    seen_clear = False
    seen_refresh = False
    if len(layout_text.encode("utf-8")) > MAX_LAYOUT_BYTES:
        raise BuildError(f"layout exceeds {MAX_LAYOUT_BYTES} bytes")
    for line_number, raw_line in enumerate(layout_text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line == "---":
            continue
        command, separator, rest = line.partition(" ")
        command = "text" if command == "label" else command
        if seen_refresh:
            raise BuildError(f"line {line_number}: refresh must be the final command")
        if command in ("clear", "refresh"):
            if separator and rest.strip():
                raise BuildError(f"line {line_number}: {command} takes no parameters")
            if command == "clear":
                if seen_clear or seen_element:
                    raise BuildError(f"line {line_number}: clear may appear once and before all elements")
                seen_clear = True
            else:
                seen_refresh = True
            commands.append((command, {}, line_number))
            if len(commands) > MAX_COMMANDS:
                raise BuildError(f"line {line_number}: layout exceeds {MAX_COMMANDS} commands")
            continue
        if command == "switch":
            try:
                target = int(rest.strip())
            except ValueError as exc:
                raise BuildError(f"line {line_number}: switch requires a page number") from exc
            if target != page:
                raise BuildError(f"line {line_number}: switch must target the page being built ({page})")
            commands.append((command, {"target_page": target}, line_number))
            if len(commands) > MAX_COMMANDS:
                raise BuildError(f"line {line_number}: layout exceeds {MAX_COMMANDS} commands")
            continue
        if command not in ("text", "rect", "line", "hline", "image", "pixart"):
            raise BuildError(f"line {line_number}: unknown command {command!r}")
        args = parse_kv(rest, line_number)
        if command == "hline":
            _require(args, {"id", "x1", "x2", "y"}, line_number)
            _allow_only(args, {"id", "x1", "x2", "y", "width", "refresh"}, line_number)
            horizontal_y = args.pop("y")
            args["y1"] = horizontal_y
            args["y2"] = horizontal_y
            command = "line"
        if command == "text" and sanitize and isinstance(args.get("text"), str) and not args.get("dynamic_type"):
            cleaned = sanitize_text(args["text"])
            if cleaned:
                args["text"] = cleaned
        validate_element(command, args, line_number)
        if args.get("refresh", False):
            raise BuildError(f"line {line_number}: element refresh must be false; use one final refresh command")
        if args["id"] in element_ids:
            raise BuildError(f"line {line_number}: duplicate element id {args['id']!r}")
        element_ids.add(args["id"])
        seen_element = True
        if len(element_ids) > MAX_ELEMENTS:
            raise BuildError(f"line {line_number}: layout exceeds the {MAX_ELEMENTS}-element device limit")
        commands.append((command, args, line_number))
        if len(commands) > MAX_COMMANDS:
            raise BuildError(f"line {line_number}: layout exceeds {MAX_COMMANDS} commands")
    if not commands:
        raise BuildError("layout contains no commands")
    # Legacy layouts may switch before clearing. Defer and coalesce all display
    # requests so the old/empty/intermediate layout is never explicitly shown.
    display_lines = [line for command, _, line in commands if command in ("switch", "refresh")]
    commands = [item for item in commands if item[0] not in ("switch", "refresh")]
    if display_lines:
        commands.append(("refresh", {}, display_lines[-1]))
    return commands


def prepare_images(client, commands):
    """Verify/upload every image before a page clear can occur."""
    image_commands = [(command, args) for command, args, _ in commands if command in ("image", "pixart")]
    if not image_commands:
        return
    files = client.list_images()
    available = {item.get("name"): item.get("size") for item in files if isinstance(item, dict) and isinstance(item.get("name"), str)}
    for command, args in image_commands:
        name = args["art"] if command == "pixart" else args["name"]
        required_bytes = ((args.get("w", 24) + 7) // 8) * args.get("h", 24)
        if name in available:
            if available[name] != required_bytes:
                raise BuildError(f"image {name!r} size mismatch: expected {required_bytes} bytes, stored {available[name]}")
            continue
        if command == "image":
            raise BuildError(f"device image {name!r} does not exist; upload it before building")
        client.upload_image(name, to_bitmap(ARTISTS[name]()))
        available[name] = required_bytes


RESTORE_FIELDS = {
    "text": {"id", "text", "x", "y", "font_size", "align", "max_width", "dynamic", "dynamic_type"},
    "rect": {"id", "x", "y", "w", "h", "filled"},
    "line": {"id", "x", "y", "x1", "y1", "x2", "y2", "width"},
    "image": {"id", "name", "x", "y", "w", "h"},
}


def snapshot_page(client, page):
    """Read and validate a restorable snapshot before a destructive clear."""
    elements = client.call("fridge.page.element.control", {"action": "list", "page": page})
    if not isinstance(elements, list):
        raise BuildError("cannot safely snapshot page before clear: element list is not an array")

    snapshot = []
    for index, item in enumerate(elements, 1):
        if not isinstance(item, dict) or item.get("type") not in RESTORE_FIELDS:
            raise BuildError(f"cannot safely snapshot page before clear: unsupported element {index}")
        element_type = item["type"]
        args = {key: item[key] for key in RESTORE_FIELDS[element_type] if key in item}
        if item.get("dtype") and "dynamic_type" not in args:
            args["dynamic_type"] = item["dtype"]
            args["dynamic"] = True
        validate_element(element_type, args, 0)
        snapshot.append((element_type, args))
    return snapshot


def restore_page(client, page, snapshot):
    """Best-effort restore of a validated snapshot after a failed rebuild."""
    client.call("fridge.page.control", {"action": "clear", "refresh": False, "page": page})
    for element_type, source_args in snapshot:
        args = dict(source_args)
        args["refresh"] = False
        args.update({"action": "add", "page": page, "type": element_type})
        if element_type == "line":
            args.setdefault("x", args["x1"])
            args.setdefault("y", args["y1"])
        client.call("fridge.page.element.control", args)



def verify_elements(client, page, commands, exact=False):
    """Read back every written element before presenting, not just HTTP status."""
    expected = []
    for kind, source, _ in commands:
        if kind in ("clear", "refresh", "switch"):
            continue
        args = dict(source)
        args.pop("refresh", None)
        if kind == "pixart":
            kind = "image"
            args["name"] = args.pop("art")
            args.setdefault("w", 24)
            args.setdefault("h", 24)
        args["type"] = kind
        if kind == "line":
            args.pop("x", None)
            args.pop("y", None)
        # List responses expose dtype, not the legacy dynamic flag. Clock/date
        # text is computed on device and changes independently of a write.
        args.pop("dynamic", None)
        if args.get("dynamic_type"):
            args["dtype"] = args.pop("dynamic_type")
            args.pop("text", None)
        expected.append(args)
    if not expected and not exact:
        return
    elements = client.call("fridge.page.element.control", {"action": "list", "page": page})
    if not isinstance(elements, list):
        raise BuildError("cannot verify elements: element list is not an array")
    actual = {item.get("id"): item for item in elements if isinstance(item, dict)}
    if exact and (set(actual) != {item["id"] for item in expected} or len(actual) != len(elements)):
        raise BuildError("readback element IDs differ from the complete layout")
    for wanted in expected:
        element_id = wanted["id"]
        item = actual.get(element_id)
        if item is None:
            raise BuildError(f"element {element_id!r} missing during verification")
        for key, value in wanted.items():
            if item.get(key) != value:
                label = "geometry mismatch" if wanted["type"] == "line" else "readback mismatch"
                raise BuildError(f"element {element_id!r} {label}: {key} expected {value!r}, stored {item.get(key)!r}")


def require_page(client, page, editable=False):
    """Use the live registry to determine whether a page is editable."""
    if page == 1 and not editable:
        return {"page": 1, "builtin": True}
    if not 2 <= page <= 15:
        raise BuildError("chat page 1 is read-only; custom pages use 2-15")
    pages = client.call("fridge.page.control", {"action": "list"})
    entry = next((p for p in pages if isinstance(p, dict) and p.get("page") == page), None) if isinstance(pages, list) else None
    if entry is None:
        raise BuildError(f"custom page {page} does not exist; list/create it first")
    if editable and entry.get("builtin") is not False:
        raise BuildError(f"page {page} is not marked editable by the device (expected builtin=false)")
    return entry


def build_page(client, page, layout_text, delay=0.0, output=print, backup_path=None, sanitize=False):
    """Validate the entire layout before applying any device mutation."""
    commands = parse_layout(layout_text, page, sanitize=sanitize)
    require_page(client, page, editable=True)
    has_clear = any(command == "clear" for command, _, _ in commands)
    prepare_images(client, commands)
    snapshot = snapshot_page(client, page) if has_clear else None
    if has_clear and backup_path:
        try:
            with open(backup_path, "w", encoding="utf-8") as handle:
                json.dump({"page": page, "elements": [dict(args, type=kind) for kind, args in snapshot]},
                          handle, ensure_ascii=False, indent=2)
        except OSError as exc:
            raise BuildError(f"cannot save backup; page was not cleared: {exc}") from exc
        output(f"Backup: {backup_path}")
    element_count = 0
    clear_attempted = False
    verified = False
    presenting = False

    try:
        for command, source_args, line_number in commands:
            if command == "clear":
                tool = "fridge.page.control"
                args = {"action": "clear", "refresh": False, "page": page}
                clear_attempted = True
                result = client.call(tool, args)
            elif command == "refresh":
                verify_elements(client, page, commands, exact=has_clear)
                verified = True
                presenting = True
                # Present once after readback. Firmware uses partial refresh for
                # small same-page windows and full refresh for large windows or page changes.
                result = client.call("fridge.pagemanager", {
                    "target_page": page,
                    "refresh_mode": "auto",
                })
            else:
                args = dict(source_args)
                args.setdefault("refresh", False)
                actual_type = "image" if command == "pixart" else command
                if command == "pixart":
                    art = args.pop("art")
                    args.setdefault("w", 24)
                    args.setdefault("h", 24)
                    args["name"] = art

                args.update({"page": page, "action": "add", "type": actual_type})
                if actual_type == "line":
                    args.setdefault("x", args["x1"])
                    args.setdefault("y", args["y1"])
                result = client.call("fridge.page.element.control", args)
                element_count += 1
            output(f"line {line_number}: {command} -> {result.get('status', 'ok') if isinstance(result, dict) else 'ok'}")
            if delay:
                time.sleep(delay)
        if not verified:
            verify_elements(client, page, commands, exact=has_clear)
    except AmbiguousMutationError:
        output("Stopped: outcome unknown; no automatic retry or rollback. Read the page before writing again.")
        raise
    except Exception as exc:
        if clear_attempted and not presenting:
            try:
                restore_page(client, page, snapshot)
                output(f"Rollback restored {len(snapshot)} prior element(s) on page {page}")
            except Exception as rollback_exc:
                raise BuildError(f"build failed ({exc}); rollback also failed ({rollback_exc})") from exc
        raise
    output(f"Done: {element_count} element(s) on page {page}")
    return element_count


def make_parser():
    parser = argparse.ArgumentParser(description="Build a validated Yunmo e-paper layout")
    parser.add_argument("host", help="private/LAN device IP or hostname (without http://)")
    parser.add_argument("page", type=int, help="existing custom page 2-15; list pages first")
    parser.add_argument("layout", nargs="?", default="-", help="layout file, or - for stdin")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--delay", type=float, default=0.0, help="optional delay between serial requests")
    parser.add_argument("--backup", help="write a restorable pre-clear element snapshot to this JSON file")
    parser.add_argument("--allow-public", action="store_true", help="allow a public target (unsafe; LAN-only by default)")
    parser.add_argument("--check", action="store_true", help="validate only; do not contact or mutate the device")
    parser.add_argument("--sanitize", action="store_true", help="auto-replace/strip firmware-unsafe glyphs (e.g. · — emoji)")
    parser.add_argument("--strict", action="store_true", help="fail validation when overlap or unsafe-glyph warnings exist")
    parser.add_argument("--preview", help="write an offline 296x128 preview PNG to this path")
    parser.add_argument("--asset-dir", help="optional directory of .bin image assets for --preview rendering")
    return parser


def read_layout_stream(stream, source_name):
    raw = stream.read(MAX_LAYOUT_BYTES + 1)
    if len(raw) > MAX_LAYOUT_BYTES:
        raise BuildError(f"layout exceeds {MAX_LAYOUT_BYTES} bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BuildError(f"{source_name} is not valid UTF-8") from exc


def main(argv=None):
    parser = make_parser()
    args = parser.parse_intermixed_args(argv) if hasattr(parser, "parse_intermixed_args") else parser.parse_args(argv)
    if args.delay < 0 or args.delay > 10:
        raise BuildError("delay must be in [0, 10] seconds")
    normalize_host(args.host, allow_public=args.allow_public)
    if not 1 <= args.port <= 65535:
        raise BuildError("port must be between 1 and 65535")
    if args.timeout <= 0 or args.timeout > 120:
        raise BuildError("timeout must be in (0, 120] seconds")
    if args.layout == "-":
        layout_text = read_layout_stream(sys.stdin.buffer, "stdin layout")
    else:
        try:
            with open(args.layout, "rb") as handle:
                layout_text = read_layout_stream(handle, args.layout)
        except OSError as exc:
            raise BuildError(f"cannot read layout: {exc}") from exc
    commands = parse_layout(layout_text, args.page, sanitize=args.sanitize)
    warnings = analyze_layout_warnings(commands)
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    if args.preview:
        render_layout_preview(commands, args.preview, scale=2, asset_dir=args.asset_dir)
        print(f"Preview: {args.preview}")
    if args.strict and warnings:
        raise BuildError(f"strict layout check failed with {len(warnings)} warning(s)")
    if args.check:
        element_count = sum(command not in ("clear", "switch", "refresh") for command, _, _ in commands)
        print(f"Valid: {element_count} element(s), {len(commands)} command(s)")
        return 0
    client = DeviceClient(args.host, port=args.port, timeout=args.timeout, allow_public=args.allow_public)
    client.health()
    build_page(client, args.page, layout_text, delay=args.delay, backup_path=args.backup, sanitize=args.sanitize)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
