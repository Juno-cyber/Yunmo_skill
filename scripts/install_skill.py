#!/usr/bin/env python3
"""Install this skill for Hermes, Codex, DeepSeek Harness (DSH), or an explicit directory."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent.parent
GROUPS = {
    "scripts": ("*.py",),
    "references": ("*.md",),
    "templates": ("*.sh", "*.md", "*.svg", "*.layout"),
    "assets": ("*.json", "*.bin", "*.png"),
    "a2a": ("*.mjs", "*.js", "*.json", "*.yml"),
    "a2a/locale": ("*.json",),
}
SOURCE_RECORD = ".yunmo-source.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dsh_a2a_setup as a2a  # noqa: E402


def source_remote():
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"], cwd=SOURCE,
            capture_output=True, text=True, timeout=2, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def source_commit():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=SOURCE,
            capture_output=True, text=True, timeout=2, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def install(target, dry_run=False):
    target = Path(os.path.abspath(os.path.expanduser(str(target))))
    if any(p.is_symlink() for p in (target, *target.parents)):
        raise ValueError("deployment target contains symlinks")
    resolved = target.resolve()
    if resolved == Path.home().resolve() or resolved in SOURCE.parents or SOURCE == resolved or SOURCE in resolved.parents:
        raise ValueError("unsafe deployment target (home, source or overlapping directory)")
    if target.exists() and any(p.is_symlink() for p in target.rglob("*")):
        raise ValueError("deployment target contains symlinks")
    copies = [(SOURCE / name, target / name) for name in ("SKILL.md", "requirements-optional.txt")]
    removals = []
    for group, patterns in GROUPS.items():
        group_src = SOURCE / group
        if not group_src.is_dir():
            continue
        for pattern in patterns:
            copies.extend((path, target / group / path.name) for path in sorted(group_src.glob(pattern)) if path.is_file())
            removals.extend(path for path in (target / group).glob(pattern)
                            if path.is_file() and not (group_src / path.name).exists())
    for source, destination in copies:
        print(f"COPY {source.relative_to(SOURCE)} -> {destination}")
        if not dry_run:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    for path in removals:
        print(f"REMOVE stale {path}")
        if not dry_run:
            path.unlink()
    print(f"WRITE {SOURCE_RECORD} -> {target / SOURCE_RECORD}")
    if not dry_run:
        (target / SOURCE_RECORD).write_text(json.dumps({
            "source": str(SOURCE), "remote": source_remote(),
            "commit": source_commit(),
        }, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{'Dry run complete' if dry_run else 'Deployed'}: {target}")
    return target


def _print_a2a_status(dsh_home: Path, profile: str) -> int:
    config_path = dsh_home / "yunmo-a2a.json"
    bundle_info = a2a.read_bundle_status(dsh_home, profile=profile)
    cfg = a2a.load_a2a_config(config_path)
    port = int(cfg.get("port", a2a.DEFAULT_PORT))
    health = a2a.probe_local_health(port)
    lan_ip = a2a.detect_lan_ip()
    print(f"DSH Profile       : {bundle_info['manifest_path']}")
    print(f"Bundle Installed  : {'yes' if bundle_info['installed'] else 'no'} ({a2a.BUNDLE_NAME})")
    print(f"Bundle Enabled    : {'yes' if bundle_info['enabled'] else 'no'}")
    print(f"Config File       : {config_path} ({'exists' if config_path.is_file() else 'missing'})")
    print(f"Token Configured  : {'yes' if cfg.get('token') else 'no (loopback only)'}")
    print(f"Rate Limit        : {cfg.get('rateLimitPerMinute', a2a.DEFAULT_RATE_LIMIT)} req/min")
    print(f"Session Mode      : {cfg.get('sessionMode', a2a.DEFAULT_SESSION_MODE)}")
    print(f"Default Permission: {cfg.get('defaultPermissionPreset', a2a.DEFAULT_PERMISSION_PRESET)}")
    print(f"Yunmo A2A URL     : http://{lan_ip}:{port}{cfg.get('path', '/a2a/task')}")
    if health:
        rl = health.get("rate_limit", {})
        ws = health.get("ws_bridge", {})
        ws_devs = ws.get("devices") if isinstance(ws.get("devices"), list) else []
        ws_online = [f"{d.get('name', 'Yunmo')}@{d.get('ip')}:{d.get('port')}" for d in ws_devs if d.get("connected")]
        print(f"Live Listener     : RUNNING ({health.get('listen')}, active_session={health.get('active_session_id')}, "
              f"rate_used={rl.get('used_in_last_minute', 0)}/{rl.get('limit_per_minute', '?')})")
        print(f"WS Auto-Connect   : {'ON' if ws.get('enabled', True) else 'OFF'} "
              f"({', '.join(ws_online) if ws_online else 'scanning LAN for Yunmo...'})")
    else:
        print(f"Live Listener     : NOT RUNNING on 127.0.0.1:{port} (start DSH or enable {a2a.BUNDLE_NAME} in DSH Plugins UI)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=("hermes", "codex", "dsh"), default="hermes")
    parser.add_argument("--target", help="explicit directory; overrides --agent")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--dsh-home", help="DSH home directory (default: $DSH_HOME or ~/.dsh)")
    parser.add_argument("--dsh-profile", default="web", help="DSH profile to register A2A plugin in (default: web)")
    parser.add_argument("--with-a2a", action="store_true",
                        help="install and auto-register the DSH native Yunmo A2A plugin (no --patch needed)")
    parser.add_argument("--enable-a2a", action="store_true", help="enable the DSH Yunmo A2A plugin in cordis.patch.yml")
    parser.add_argument("--disable-a2a", action="store_true", help="disable the DSH Yunmo A2A plugin in cordis.patch.yml")
    parser.add_argument("--uninstall-a2a", action="store_true", help="remove the DSH Yunmo A2A plugin from cordis.patch.yml")
    parser.add_argument("--a2a-status", action="store_true", help="print DSH Yunmo A2A registration and live listener status")
    parser.add_argument("--a2a-port", type=int, help="A2A HTTP listen port (default: 3081)")
    parser.add_argument("--rate-limit", type=int, help="A2A max requests per minute (default: 10)")
    parser.add_argument("--a2a-token", help="explicit Bearer token (default: auto-generate 256-bit token)")
    parser.add_argument("--rotate-token", action="store_true", help="generate a fresh random Bearer token")
    parser.add_argument("--session-mode", choices=("reuse", "new"), help="A2A session policy (default: reuse)")
    parser.add_argument("--permission-preset", help="initial permission preset for newly created A2A sessions (default: workspace-write)")
    parser.add_argument("--pair", action="store_true", help="configure Yunmo device /api/remote_agent with local A2A URL and token")
    parser.add_argument("--device-ip", help="explicit Yunmo device IP for --pair (auto-discovered if omitted)")
    args = parser.parse_args(argv)

    dsh_home = a2a.resolve_dsh_home(args.dsh_home)

    if args.a2a_status:
        return _print_a2a_status(dsh_home, args.dsh_profile)

    if args.uninstall_a2a:
        manifest_path = a2a.sync_profile_bundle(
            dsh_home, SOURCE / "a2a",
            profile=args.dsh_profile, uninstall=True, dry_run=args.dry_run,
        )
        print(f"{'Would remove' if args.dry_run else 'Removed'} {a2a.BUNDLE_NAME} from {manifest_path}")
        return 0

    if args.disable_a2a and not args.with_a2a:
        target = Path(args.target) if args.target else (dsh_home / "skills" / "yunmo-control")
        a2a_dir = target / "a2a" if (target / "a2a" / "package.json").is_file() else (SOURCE / "a2a")
        manifest_path = a2a.sync_profile_bundle(
            dsh_home, a2a_dir,
            profile=args.dsh_profile, enabled=False, dry_run=args.dry_run,
        )
        print(f"{'Would disable' if args.dry_run else 'Disabled'} {a2a.BUNDLE_NAME} in {manifest_path}")
        return 0

    if args.agent == "codex":
        default = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "skills" / "yunmo-control"
    elif args.agent == "dsh":
        default = dsh_home / "skills" / "yunmo-control"
    else:
        default = Path.home() / ".hermes" / "skills" / "smart-home" / "yunmo-control"

    target = install(args.target or os.environ.get("YUNMO_SKILL_DIR") or default, args.dry_run)

    wants_a2a = args.with_a2a or args.enable_a2a or args.pair
    if wants_a2a:
        if args.agent != "dsh" and not args.target:
            print("Note: A2A native bundle registration targets DSH home:", dsh_home)
        a2a_dir = (target / "a2a") if not args.dry_run else (SOURCE / "a2a")
        config_path, cfg = a2a.ensure_a2a_config(
            dsh_home,
            port=args.a2a_port,
            rate_limit=args.rate_limit,
            token=args.a2a_token,
            rotate_token=args.rotate_token,
            session_mode=args.session_mode,
            permission_preset=args.permission_preset,
            dry_run=args.dry_run,
        )
        manifest_path = a2a.sync_profile_bundle(
            dsh_home, a2a_dir,
            profile=args.dsh_profile, enabled=not args.disable_a2a, dry_run=args.dry_run,
        )
        lan_ip = a2a.detect_lan_ip()
        a2a_url = f"http://{lan_ip}:{cfg['port']}{cfg['path']}"
        print(f"A2A Config : {config_path} (mode 0600, token={'set' if cfg['token'] else 'unset'})")
        print(f"DSH Bundle : {a2a.BUNDLE_NAME} in {manifest_path} ({'disabled' if args.disable_a2a else 'enabled'})")
        print(f"A2A URL    : {a2a_url}")
        print(f"DSH Usage  : Start DSH normally (`dsh web` or Desktop); toggle `{a2a.BUNDLE_NAME}` live in DSH Plugins UI.")

        if args.pair:
            device_ip = args.device_ip or a2a.discover_yunmo_ip()
            if not device_ip:
                raise ValueError("could not auto-discover Yunmo device on LAN; pass --device-ip <IP>")
            if args.dry_run:
                print(f"DRY-RUN PAIR: would POST {a2a_url} to http://{device_ip}:8080/api/remote_agent")
            else:
                result = a2a.pair_yunmo_device(device_ip, a2a_url=a2a_url, token=cfg["token"])
                print(f"Paired Yunmo ({device_ip}): {json.dumps(result, ensure_ascii=False)}")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
