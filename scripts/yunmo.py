#!/usr/bin/env python3
"""Portable, JSON-output Yunmo device control. No shell/curl or third-party packages."""

import argparse
import json
import sys
import urllib.parse

from quick_page_builder import BuildError, DeviceClient, DEFAULT_TIMEOUT, require_page


DOCUMENTED_TOOLS = {
    "device.network.info",
    "fridge.canvas.control",
    "fridge.page.control",
    "fridge.page.element.control",
    "fridge.pagemanager",
}


def existing_page(client, page):
    return require_page(client, page)


def validate_websocket_url(value):
    if not value or len(value.encode("utf-8")) > 512 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or "#" in value or "\\" in value:
        raise BuildError("WebSocket URL must be at most 512 UTF-8 bytes, without whitespace, controls or fragments")
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("ws", "wss") or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise BuildError("use a complete ws:// or wss:// URL without embedded credentials")
    try:
        parsed.port
    except ValueError as exc:
        raise BuildError("invalid WebSocket port") from exc
    return value


def read_json_object(path, limit=96 * 1024):
    if path == "-":
        raw = sys.stdin.buffer.read(limit + 1)
    else:
        with open(path, "rb") as handle:
            raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise BuildError(f"JSON request is too large (max {limit} bytes)")
    value = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise BuildError("JSON request must contain an object")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="LAN IP/hostname from discovery")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--expect-mac", help="refuse a different device before any write")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health")
    sub.add_parser("diagnostics", help="read runtime telemetry (heap, refresh/anti-ghost counts, voice, network)")
    sub.add_parser("pages")
    for command in ("elements", "layout"):
        item = sub.add_parser(command)
        item.add_argument("page", type=int, choices=range(2 if command == "elements" else 1, 16))
    show = sub.add_parser("show")
    show.add_argument("page", type=int, choices=range(1, 16))
    show.add_argument("--refresh-mode", choices=("auto", "full", "partial"), default="auto")
    show.add_argument("--sound", choices=("default", "helper_done", "silent"), default="default")
    home = sub.add_parser("home", help="read, or set both page and timeout in minutes")
    home.add_argument("--page", type=int, choices=range(1, 16))
    home.add_argument("--timeout-min", type=int, choices=range(61))
    name = sub.add_parser("name")
    name.add_argument("--set", dest="new_name", help="empty string resets the default name")
    voice = sub.add_parser("voice", help="read/set WebSocket URL only; restart separately to apply")
    voice.add_argument("--url", help="ws:// or wss:// URL; omitted means read only")
    voice_config = sub.add_parser("voice-config", help="read Yunmo voice configuration (standard/Qwen realtime)")
    voice_config.add_argument("--config-file", help="POST a revisioned JSON patch, or - for stdin")
    agent = sub.add_parser("agent", help="read Agent state or submit an explicit Agent API request")
    agent.add_argument("--request-file", help="JSON request object, or - for stdin; omitted sends op=get")
    sub.add_parser("a2a-status", help="read Yunmo A2A task ledger and quiet_hours status")
    report = sub.add_parser("report", help="report an A2A task completion/failure back to Yunmo")
    report.add_argument("--job", dest="job_id", default="", help="A2A job_id for deduplication and ledger linking")
    report.add_argument("--session", dest="session_name", default="",
                        help="optional named desktop session/role (e.g. 财务, 行政) for ledger & voice attribution")
    report.add_argument("--status", choices=("done", "failed"), default="done")
    report.add_argument("--page", type=int, choices=range(0, 16), default=0, help="updated page (0 if none)")
    report.add_argument("--summary", default="", help="concise result summary written to Yunmo's 2h context ledger")
    report.add_argument("--speak", default="", help="optional spoken announcement text for --mode speak")
    report.add_argument("--mode", choices=("silent", "chime", "speak"), default="",
                        help="notification tier (default: speak if --speak is set, else chime)")
    report.add_argument("--followup", action="store_true",
                        help="keep Yunmo listening for ~15s after proactive speech so user can reply directly")
    call = sub.add_parser("call", help="call a documented MCP tool with a JSON args file")
    call.add_argument("tool")
    call.add_argument("--args-file", help="UTF-8 JSON object, or - for stdin; default {}")
    args = parser.parse_args(argv)

    # Reject bad input locally before contacting hardware.
    body = None
    if args.command == "voice" and args.url is not None:
        validate_websocket_url(args.url)
    if args.command == "home" and ((args.page is None) != (args.timeout_min is None)):
        raise BuildError("home writes require both --page and --timeout-min")
    if args.command == "name" and args.new_name is not None:
        if len(args.new_name.encode("utf-8")) > 64 or any(ord(c) < 32 or ord(c) == 127 for c in args.new_name):
            raise BuildError("device name must be at most 64 UTF-8 bytes without control characters")
    if args.command == "voice-config" and args.config_file:
        body = read_json_object(args.config_file)
        if isinstance(body.get("revision"), bool) or not isinstance(body.get("revision"), int):
            raise BuildError("voice-config writes require the latest integer revision")
    if args.command == "agent":
        body = read_json_object(args.request_file) if args.request_file else {"op": "get"}
        if not isinstance(body.get("op"), str) or not body["op"]:
            raise BuildError("Agent requests require a nonempty string op")
    if args.command == "report":
        summary = args.summary.strip()
        speak = args.speak.strip()
        job_id = args.job_id.strip()
        session_name = args.session_name.strip()
        if not summary and not speak:
            raise BuildError("report requires --summary and/or --speak")
        if len(job_id.encode("utf-8")) > 64 or any(ord(c) < 32 or ord(c) == 127 for c in job_id):
            raise BuildError("--job must be at most 64 UTF-8 bytes without control characters")
        if len(session_name.encode("utf-8")) > 48 or any(ord(c) < 32 or ord(c) == 127 for c in session_name):
            raise BuildError("--session must be at most 48 UTF-8 bytes without control characters")
        if len(summary.encode("utf-8")) > 400:
            raise BuildError("--summary must be at most 400 UTF-8 bytes")
        if len(speak.encode("utf-8")) > 256:
            raise BuildError("--speak must be at most 256 UTF-8 bytes")
        notify_mode = args.mode or ("speak" if speak else "chime")
        body = {
            "status": args.status,
            "page": args.page,
            "summary": summary or speak,
            "notify_mode": notify_mode,
            "expect_followup": bool(args.followup),
        }
        if job_id:
            body["job_id"] = job_id
        if session_name:
            body["session_name"] = session_name
        if speak:
            body["speak_text"] = speak
    if args.command == "call":
        if args.tool not in DOCUMENTED_TOOLS:
            raise BuildError("tool is outside the Yunmo display-control API")
        body = {}
        if args.args_file:
            body = read_json_object(args.args_file, 4095)

    client = DeviceClient(args.host, args.port, args.timeout)
    health = client.health()
    if args.expect_mac and str(health.get("mac", "")).lower() != args.expect_mac.lower():
        raise BuildError("device MAC differs from --expect-mac; no write performed")
    voice_write = (args.command == "voice" and args.url is not None) or (
        args.command == "voice-config" and body is not None
    )
    if voice_write and health.get("audio_ready") is False:
        raise BuildError("device audio is not ready; no voice configuration was written")
    if args.command == "health":
        result = health
    elif args.command == "diagnostics":
        result = client.http_json("/api/diagnostics")
    elif args.command == "pages":
        result = client.call("fridge.page.control", {"action": "list"})
    elif args.command == "elements":
        require_page(client, args.page, editable=True)
        result = client.call("fridge.page.element.control", {"action": "list", "page": args.page})
    elif args.command == "show":
        existing_page(client, args.page)
        show_args = {
            "target_page": args.page,
            "refresh_mode": args.refresh_mode,
        }
        if args.sound != "default":
            show_args["sound"] = args.sound
        result = client.call("fridge.pagemanager", show_args)
    elif args.command == "layout":
        existing_page(client, args.page)
        result = client.http_json(f"/api/page_layout?page={args.page}")
    elif args.command == "home":
        if args.page is not None:
            existing_page(client, args.page)
            body = {"page": args.page, "timeout_min": args.timeout_min}
        result = client.http_json("/api/home_page", body)
    elif args.command == "voice":
        result = client.http_json("/api/websocket_url", None if args.url is None else {"url": args.url})
    elif args.command == "voice-config":
        result = client.http_json("/api/voice_config", body)
    elif args.command == "agent":
        result = client.http_json("/api/agent", body)
    elif args.command == "a2a-status":
        result = client.http_json("/api/a2a_result")
    elif args.command == "report":
        result = client.http_json("/api/a2a_result", body)
    elif args.command == "name":
        result = client.http_json("/api/device_name", None if args.new_name is None else {"name": args.new_name})
    else:
        result = client.call(args.tool, body)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (BuildError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
