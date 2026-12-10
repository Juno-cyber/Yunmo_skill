"""Tests for DeepSeek Harness (DSH) native Yunmo A2A installation, config, security, and live boot."""

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    zstd = None
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dsh_a2a_setup as a2a  # noqa: E402
import install_skill  # noqa: E402

DSH_REPO = Path(os.environ.get("DSH_REPO") or (ROOT.parent / "deepseek-harness"))


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_json(url: str, method: str = "GET", payload: dict | None = None, headers: dict | None = None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        with err:
            raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"raw": raw}
        return err.code, dict(err.headers), body


class DshA2aSetupTests(unittest.TestCase):
    def test_install_preserves_existing_patch_and_toggles_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            dsh_home = Path(tmp) / "dsh-home"
            patch_path = dsh_home / "profiles" / "web" / "cordis.patch.yml"
            patch_path.parent.mkdir(parents=True, exist_ok=True)
            existing_yaml = (
                "- id: agent-default-model\n"
                "  name: \"@deepseek-ai/dsh-agent-default-model\"\n"
                "  config:\n"
                "    model: deepseek-flash\n"
            )
            patch_path.write_text(existing_yaml, encoding="utf-8")

            rc = install_skill.main([
                "--agent", "dsh",
                "--dsh-home", str(dsh_home),
                "--with-a2a",
                "--a2a-port", "3199",
                "--rate-limit", "10",
            ])
            self.assertEqual(rc, 0)

            plugin_file = dsh_home / "skills" / "yunmo-control" / "a2a" / "yunmo-a2a-plugin.mjs"
            self.assertTrue(plugin_file.is_file())

            cfg_path = dsh_home / "yunmo-a2a.json"
            self.assertTrue(cfg_path.is_file())
            self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(cfg["port"], 3199)
            self.assertEqual(cfg["rateLimitPerMinute"], 10)
            self.assertEqual(cfg["defaultPermissionPreset"], "workspace-write")
            self.assertEqual(cfg["sessionMode"], "reuse")
            self.assertFalse(cfg["allowUnauthenticatedLan"])
            self.assertEqual(len(cfg["token"]), 64)

            # Re-running keeps existing token unless --rotate-token is given.
            first_token = cfg["token"]
            install_skill.main(["--agent", "dsh", "--dsh-home", str(dsh_home), "--with-a2a"])
            cfg2 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(cfg2["token"], first_token)

            # Existing profile patch entry is preserved and bundle is registered & enabled.
            manifest_path = dsh_home / "profiles" / "web" / "package.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn("dsh-yunmo-a2a", manifest["dependencies"])
            self.assertIn("dsh-yunmo-a2a", manifest["dsh"]["profile"]["bundles"])
            self.assertTrue((dsh_home / "profiles" / "web" / "node_modules" / "dsh-yunmo-a2a" / "package.json").is_file())
            self.assertIn("agent-default-model", patch_path.read_text(encoding="utf-8"))
            self.assertNotIn(first_token, manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(a2a.read_bundle_status(dsh_home)["enabled"], True)

            # Disable -> enabled: False; Enable -> enabled: True; Uninstall -> cleanly removed.
            install_skill.main(["--agent", "dsh", "--dsh-home", str(dsh_home), "--disable-a2a"])
            self.assertEqual(a2a.read_bundle_status(dsh_home)["installed"], True)
            self.assertEqual(a2a.read_bundle_status(dsh_home)["enabled"], False)

            install_skill.main(["--agent", "dsh", "--dsh-home", str(dsh_home), "--enable-a2a"])
            self.assertEqual(a2a.read_bundle_status(dsh_home)["enabled"], True)

            install_skill.main(["--agent", "dsh", "--dsh-home", str(dsh_home), "--uninstall-a2a"])
            self.assertEqual(a2a.read_bundle_status(dsh_home)["installed"], False)
            self.assertIn("agent-default-model", patch_path.read_text(encoding="utf-8"))

    def test_pair_posts_remote_agent_config_to_device(self):
        received = []

        class MockYunmo(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                received.append((self.path, self.headers.get("Origin"), body))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok", "enabled": True}).encode("utf-8"))

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockYunmo)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            res = a2a.pair_yunmo_device(
                "127.0.0.1",
                device_port=server.server_port,
                a2a_url="http://192.168.1.8:3081/a2a/task",
                token="secret-abc",
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(len(received), 1)
            path, origin, body = received[0]
            self.assertEqual(path, "/api/remote_agent")
            self.assertEqual(origin, f"http://127.0.0.1:{server.server_port}")
            self.assertEqual(body, {
                "enabled": True,
                "url": "http://192.168.1.8:3081/a2a/task",
                "token": "secret-abc",
            })
        finally:
            server.shutdown()
            server.server_close()

    @unittest.skipUnless(DSH_REPO.is_dir(), "deepseek-harness repository not present")
    def test_plain_dsh_web_autoloads_plugin_with_auth_rate_limit_and_reuse(self):
        a2a_port = find_free_port()
        token = "yunmo-skill-test-token-256bit"
        with tempfile.TemporaryDirectory() as tmp_home:
            dsh_home = Path(tmp_home)
            # Install skill + auto-register plugin into $DSH_HOME/profiles/web/cordis.patch.yml
            rc = install_skill.main([
                "--agent", "dsh",
                "--dsh-home", str(dsh_home),
                "--with-a2a",
                "--a2a-port", str(a2a_port),
                "--a2a-token", token,
                "--rate-limit", "2",
            ])
            self.assertEqual(rc, 0)

            env = os.environ.copy()
            env["DSH_HOME"] = str(dsh_home)
            env["DSH_TELEMETRY_DISABLED"] = "1"
            # Notice: plain `dsh web --no-open --port 0` with NO `--patch` argument!
            proc = subprocess.Popen(
                ["pnpm", "--dir", str(DSH_REPO), "dsh", "web", "--no-open", "--port", "0"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            try:
                base_url = f"http://127.0.0.1:{a2a_port}"
                health = None
                deadline = time.monotonic() + 25.0
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        output = proc.stdout.read() if proc.stdout else ""
                        self.fail(f"plain dsh web exited prematurely ({proc.returncode}):\n{output}")
                    try:
                        status, _, body = http_json(f"{base_url}/a2a/health")
                        if status == 200:
                            health = body
                            break
                    except Exception:
                        time.sleep(0.25)

                self.assertIsNotNone(health, "Timed out waiting for auto-loaded yunmo-a2a-ingress")
                self.assertTrue(health["enabled"])
                self.assertTrue(health["token_required"])
                self.assertEqual(health["session_mode"], "reuse")
                self.assertEqual(health["default_permission_preset"], "workspace-write")
                self.assertEqual(health["rate_limit"]["limit_per_minute"], 2)

                # 1. Missing token -> 401
                status, _, err = http_json(f"{base_url}/a2a/task", method="POST", payload={"task": "unauth"})
                self.assertEqual(status, 401)
                self.assertEqual(err.get("error"), "unauthorized")

                # 2. First authorized task -> 202 and persists 1 session with workspace-write
                headers = {"Authorization": f"Bearer {token}"}
                status, _, acc1 = http_json(
                    f"{base_url}/a2a/task",
                    method="POST",
                    payload={"task": "首条自动加载测试任务", "device_ip": "192.168.1.99", "target_page": 3},
                    headers=headers,
                )
                self.assertEqual(status, 202)
                self.assertEqual(acc1["session_mode"], "reuse")

                sessions_dir = dsh_home / "sessions"
                wait_deadline = time.monotonic() + 10.0
                session_files = []
                text = ""
                while time.monotonic() < wait_deadline:
                    if sessions_dir.is_dir():
                        session_files = list(sessions_dir.rglob("session.v4.jsonl*"))
                        if session_files:
                            raw = session_files[0].read_bytes()
                            try:
                                if session_files[0].suffix == ".zstd":
                                    text = zstd.decompress(raw).decode("utf-8", "replace") if zstd is not None else ""
                                else:
                                    text = raw.decode("utf-8", "replace")
                            except Exception:
                                text = ""
                            if "首条自动加载测试任务" in text:
                                break
                    time.sleep(0.15)
                self.assertEqual(len(session_files), 1)
                self.assertIn("workspace-write", text)
                self.assertIn("首条自动加载测试任务", text)

                # 3. Second authorized task -> 202 and reuses the exact same session
                status, _, acc2 = http_json(
                    f"{base_url}/a2a/task",
                    method="POST",
                    payload={"task": "第二条复用历史会话任务", "device_ip": "192.168.1.99", "target_page": 3},
                    headers=headers,
                )
                self.assertEqual(status, 202)

                wait_deadline = time.monotonic() + 10.0
                while time.monotonic() < wait_deadline:
                    session_files = list(sessions_dir.rglob("session.v4.jsonl*"))
                    if session_files:
                        raw = session_files[0].read_bytes()
                        try:
                            if session_files[0].suffix == ".zstd":
                                text = zstd.decompress(raw).decode("utf-8", "replace") if zstd is not None else ""
                            else:
                                text = raw.decode("utf-8", "replace")
                        except Exception:
                            text = ""
                        if "第二条复用历史会话任务" in text:
                            break
                    time.sleep(0.15)
                self.assertEqual(len(session_files), 1)
                self.assertIn("首条自动加载测试任务", text)
                self.assertIn("第二条复用历史会话任务", text)

                # 4. Third request within 1 minute hits rate limit (limit=2) -> 429 + Retry-After
                status, resp_headers, err429 = http_json(
                    f"{base_url}/a2a/task",
                    method="POST",
                    payload={"task": "触发限流的第三条任务", "device_ip": "192.168.1.99", "target_page": 3},
                    headers=headers,
                )
                self.assertEqual(status, 429)
                self.assertIn("rate limit", err429.get("error", ""))
                retry_after = resp_headers.get("Retry-After") or resp_headers.get("retry-after")
                self.assertTrue(retry_after and int(retry_after) >= 1)
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
