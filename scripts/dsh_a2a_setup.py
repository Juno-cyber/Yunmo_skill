#!/usr/bin/env python3
"""Manage DeepSeek Harness (DSH) native Yunmo A2A bundle install, live toggle, and device pairing."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import urllib.error
import urllib.request

BUNDLE_NAME = "dsh-yunmo-a2a"
PLUGIN_ID = "yunmo-a2a-ingress"
BLOCK_START = f"# >>> {PLUGIN_ID} >>>"
BLOCK_END = f"# <<< {PLUGIN_ID} <<<"
DEFAULT_PORT = 3081
DEFAULT_RATE_LIMIT = 10
DEFAULT_PERMISSION_PRESET = "workspace-write"
DEFAULT_SESSION_MODE = "reuse"
DEFAULT_PROFILE_BUNDLES = {
    "web": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"],
    "headless": ["@deepseek-ai/dsh-base"],
}


def resolve_dsh_home(dsh_home: str | Path | None = None) -> Path:
    raw = dsh_home or os.environ.get("DSH_HOME") or (Path.home() / ".dsh")
    return Path(os.path.abspath(os.path.expanduser(str(raw))))


def detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _write_private_file(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    os.chmod(tmp_path, mode)
    os.replace(tmp_path, path)


def load_a2a_config(config_path: Path) -> dict:
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def ensure_a2a_config(
    dsh_home: Path,
    *,
    port: int | None = None,
    rate_limit: int | None = None,
    token: str | None = None,
    rotate_token: bool = False,
    session_mode: str | None = None,
    permission_preset: str | None = None,
    dry_run: bool = False,
) -> tuple[Path, dict]:
    config_path = dsh_home / "yunmo-a2a.json"
    existing = load_a2a_config(config_path)

    effective_token = existing.get("token", "")
    if token is not None:
        effective_token = token.strip()
    elif rotate_token or not effective_token:
        effective_token = secrets.token_hex(32)

    config = {
        "host": str(existing.get("host") or "0.0.0.0"),
        "port": int(port if port is not None else existing.get("port", DEFAULT_PORT)),
        "path": str(existing.get("path") or "/a2a/task"),
        "token": effective_token,
        "allowUnauthenticatedLan": bool(existing.get("allowUnauthenticatedLan", False)),
        "workspacePath": str(existing.get("workspacePath") or (dsh_home / "yunmo-workspace")),
        "agentPreset": str(existing.get("agentPreset") or "standard"),
        "defaultPermissionPreset": str(
            permission_preset or existing.get("defaultPermissionPreset") or DEFAULT_PERMISSION_PRESET
        ),
        "sessionMode": str(session_mode or existing.get("sessionMode") or DEFAULT_SESSION_MODE),
        "sessionId": str(existing.get("sessionId") or ""),
        "rateLimitPerMinute": int(
            rate_limit if rate_limit is not None else existing.get("rateLimitPerMinute", DEFAULT_RATE_LIMIT)
        ),
        "maxBodyBytes": int(existing.get("maxBodyBytes", 65536)),
        "wsAutoConnect": bool(existing.get("wsAutoConnect", True)),
        "wsDevices": list(existing.get("wsDevices", [])) if isinstance(existing.get("wsDevices"), list) else [],
    }

    if not dry_run:
        _write_private_file(config_path, json.dumps(config, ensure_ascii=False, indent=2) + "\n", mode=0o600)
        Path(config["workspacePath"]).mkdir(parents=True, exist_ok=True)
    return config_path, config


def _cleanup_legacy_patch_entries(patch_path: Path, dry_run: bool = False) -> None:
    if not patch_path.is_file():
        return
    text = patch_path.read_text(encoding="utf-8")
    if PLUGIN_ID not in text:
        return
    block_re = re.compile(
        r"(?:\r?\n)*" + re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"(?:\r?\n)*",
        re.DOTALL,
    )
    cleaned = block_re.sub("\n", text)
    lines = cleaned.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        if re.match(rf"^-\s+id:\s*['\"]?{re.escape(PLUGIN_ID)}['\"]?\s*$", lines[i].strip()):
            i += 1
            while i < len(lines) and (lines[i].startswith("  ") or lines[i].strip() == ""):
                if lines[i].strip() == "":
                    i += 1
                    break
                i += 1
            continue
        out.append(lines[i])
        i += 1
    result = "\n".join(out).strip()
    new_content = (result + "\n") if result else "[]\n"
    if not dry_run:
        _write_private_file(patch_path, new_content, mode=0o600)


def _load_profile_manifest(profile_dir: Path, profile: str) -> dict:
    manifest_path = profile_dir / "package.json"
    if manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    default_bundles = list(DEFAULT_PROFILE_BUNDLES.get(profile, DEFAULT_PROFILE_BUNDLES["web"]))
    return {
        "name": f"dsh-profile-{profile}",
        "private": True,
        "dependencies": {},
        "dsh": {
            "profile": {
                "bundles": default_bundles,
            }
        },
    }


def read_bundle_status(dsh_home: Path, profile: str = "web") -> dict:
    profile_dir = dsh_home / "profiles" / profile
    manifest_path = profile_dir / "package.json"
    bundle_dir = profile_dir / "node_modules" / BUNDLE_NAME
    if not manifest_path.is_file():
        return {
            "installed": False,
            "enabled": False,
            "manifest_path": str(manifest_path),
            "bundle_dir": str(bundle_dir),
        }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        manifest = {}
    deps = manifest.get("dependencies") if isinstance(manifest.get("dependencies"), dict) else {}
    bundles = (
        manifest.get("dsh", {}).get("profile", {}).get("bundles")
        if isinstance(manifest.get("dsh"), dict)
        and isinstance(manifest.get("dsh", {}).get("profile"), dict)
        and isinstance(manifest.get("dsh", {}).get("profile", {}).get("bundles"), list)
        else []
    )
    installed = (BUNDLE_NAME in deps) and (bundle_dir / "package.json").is_file()
    enabled = installed and (BUNDLE_NAME in bundles)
    return {
        "installed": installed,
        "enabled": enabled,
        "manifest_path": str(manifest_path),
        "bundle_dir": str(bundle_dir),
    }


def sync_profile_bundle(
    dsh_home: Path,
    a2a_source_dir: Path,
    *,
    profile: str = "web",
    enabled: bool = True,
    uninstall: bool = False,
    dry_run: bool = False,
) -> Path:
    """Install, toggle, or uninstall `dsh-yunmo-a2a` as a native DSH profile bundle."""
    profile_dir = dsh_home / "profiles" / profile
    manifest_path = profile_dir / "package.json"
    bundle_dir = profile_dir / "node_modules" / BUNDLE_NAME
    patch_path = profile_dir / "cordis.patch.yml"

    _cleanup_legacy_patch_entries(patch_path, dry_run=dry_run)

    manifest = _load_profile_manifest(profile_dir, profile)
    deps = manifest.setdefault("dependencies", {})
    if not isinstance(deps, dict):
        deps = {}
        manifest["dependencies"] = deps
    dsh_section = manifest.setdefault("dsh", {})
    if not isinstance(dsh_section, dict):
        dsh_section = {}
        manifest["dsh"] = dsh_section
    profile_section = dsh_section.setdefault("profile", {})
    if not isinstance(profile_section, dict):
        profile_section = {}
        dsh_section["profile"] = profile_section
    bundles = profile_section.setdefault("bundles", list(DEFAULT_PROFILE_BUNDLES.get(profile, DEFAULT_PROFILE_BUNDLES["web"])))
    if not isinstance(bundles, list):
        bundles = list(DEFAULT_PROFILE_BUNDLES.get(profile, DEFAULT_PROFILE_BUNDLES["web"]))
        profile_section["bundles"] = bundles

    if uninstall:
        deps.pop(BUNDLE_NAME, None)
        profile_section["bundles"] = [b for b in bundles if b != BUNDLE_NAME]
        if not dry_run:
            if bundle_dir.exists() or bundle_dir.is_symlink():
                if bundle_dir.is_symlink():
                    bundle_dir.unlink()
                else:
                    shutil.rmtree(bundle_dir)
            if manifest_path.is_file():
                _write_private_file(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", mode=0o600)
        return manifest_path

    rel_source = os.path.relpath(a2a_source_dir.resolve(), profile_dir.resolve())
    deps[BUNDLE_NAME] = f"file:{rel_source.replace(os.sep, '/')}"
    if enabled:
        if BUNDLE_NAME not in bundles:
            bundles.append(BUNDLE_NAME)
    else:
        profile_section["bundles"] = [b for b in bundles if b != BUNDLE_NAME]

    if not dry_run:
        profile_dir.mkdir(parents=True, exist_ok=True)
        if bundle_dir.is_symlink():
            bundle_dir.unlink()
        bundle_dir.mkdir(parents=True, exist_ok=True)
        for filename in ("package.json", "cordis.patch.yml", "yunmo-a2a-plugin.mjs", "client.js"):
            src = a2a_source_dir / filename
            if not src.is_file():
                raise FileNotFoundError(f"missing bundle asset: {src}")
            shutil.copy2(src, bundle_dir / filename)
        locale_src = a2a_source_dir / "locale"
        if locale_src.is_dir():
            locale_dst = bundle_dir / "locale"
            locale_dst.mkdir(parents=True, exist_ok=True)
            for item in sorted(locale_src.glob("*.json")):
                if item.is_file():
                    shutil.copy2(item, locale_dst / item.name)
        _write_private_file(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", mode=0o600)
    return manifest_path


def probe_local_health(port: int, timeout: float = 2.0) -> dict | None:
    opener = _no_proxy_opener()
    try:
        with opener.open(f"http://127.0.0.1:{port}/a2a/health", timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return None
    return None


def pair_yunmo_device(
    device_ip: str,
    *,
    a2a_url: str,
    token: str,
    device_port: int = 8080,
    timeout: float = 5.0,
) -> dict:
    payload = json.dumps({
        "enabled": True,
        "url": a2a_url,
        "token": token,
    }).encode("utf-8")
    origin = f"http://{device_ip}:{device_port}"
    req = urllib.request.Request(
        f"{origin}/api/remote_agent",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Origin": origin,
        },
        method="POST",
    )
    opener = _no_proxy_opener()
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def discover_yunmo_ip() -> str | None:
    try:
        import yunmo_discovery
    except ImportError:
        return None
    try:
        devices = yunmo_discovery.discover_devices(timeout=3.0)
    except Exception:
        return None
    for dev in devices:
        ip = dev.get("ip") if isinstance(dev, dict) else getattr(dev, "ip", None)
        if ip:
            return str(ip)
    return None
