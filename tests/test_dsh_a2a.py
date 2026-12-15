"""Tests for DeepSeek Harness (DSH) native Yunmo A2A installation, config, security, and live boot."""

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    zstd = None
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import stat
import struct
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
            env["YUNMO_A2A_WS_AUTO_CONNECT"] = "0"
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

    @unittest.skipUnless(DSH_REPO.is_dir(), "local deepseek-harness repo not present")
    def test_ws_auto_connect_and_task_dispatch_end_to_end(self):
        """Boot plain DSH with wsAutoConnect pointed at a mock Yunmo /ws/agent server and verify task dispatch."""
        ws_guid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        received_hello = []
        received_acks = []
        ws_ready = threading.Event()
        ws_sock_holder = []

        def recv_exact(conn: socket.socket, n: int) -> bytes:
            buf = bytearray()
            while len(buf) < n:
                chunk = conn.recv(n - len(buf))
                if not chunk:
                    raise EOFError("socket closed")
                buf.extend(chunk)
            return bytes(buf)

        def read_ws_frame(conn: socket.socket):
            hdr = recv_exact(conn, 2)
            opcode = hdr[0] & 0x0F
            masked = (hdr[1] & 0x80) != 0
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", recv_exact(conn, 2))[0]
            elif length == 127:
                length = struct.unpack("!Q", recv_exact(conn, 8))[0]
            mask = recv_exact(conn, 4) if masked else b""
            data = bytearray(recv_exact(conn, length))
            if masked:
                for i in range(length):
                    data[i] ^= mask[i & 3]
            return opcode, bytes(data)

        def send_ws_text(conn: socket.socket, text: str):
            payload = text.encode("utf-8")
            n = len(payload)
            if n < 126:
                hdr = bytes([0x81, n])
            else:
                hdr = bytes([0x81, 126]) + struct.pack("!H", n)
            conn.sendall(hdr + payload)

        mock_port = find_free_port()
        stop_mock = threading.Event()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", mock_port))
        srv.listen(8)
        srv.settimeout(0.2)

        def handle_conn(conn: socket.socket):
            try:
                conn.settimeout(5.0)
                raw = b""
                while b"\r\n\r\n" not in raw:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    raw += chunk
                head = raw.split(b"\r\n\r\n", 1)[0].decode("latin1")
                lines = head.split("\r\n")
                req_line = lines[0]
                headers = {}
                for line in lines[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        headers[k.strip().lower()] = v.strip()
                if req_line.startswith("GET / "):
                    body = json.dumps({
                        "status": "ok",
                        "board": "Yunmo_x1",
                        "name": "MockYunmo",
                        "mac": "aa:bb:cc:dd:ee:ff",
                        "ip": "127.0.0.1",
                        "remote_agent_ws_endpoint": "/ws/agent",
                    }).encode("utf-8")
                    conn.sendall(
                        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin1")
                        + body
                    )
                    conn.close()
                    return
                if req_line.startswith("GET /ws/agent "):
                    key = headers["sec-websocket-key"]
                    accept = base64.b64encode(hashlib.sha1((key + ws_guid).encode("latin1")).digest()).decode("latin1")
                    conn.sendall(
                        f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("latin1")
                    )
                    ws_sock_holder.append(conn)
                    conn.settimeout(0.5)
                    while not stop_mock.is_set():
                        try:
                            opcode, data = read_ws_frame(conn)
                        except socket.timeout:
                            continue
                        except EOFError:
                            break
                        if opcode == 0x8:
                            break
                        if opcode == 0x1:
                            msg = json.loads(data.decode("utf-8"))
                            if msg.get("type") == "hello":
                                received_hello.append(msg)
                                send_ws_text(conn, json.dumps({
                                    "type": "welcome",
                                    "protocol": "yunmo-a2a/ws-v1",
                                    "device_name": "MockYunmo",
                                    "device_ip": "127.0.0.1",
                                    "device_port": mock_port,
                                    "mac": "aa:bb:cc:dd:ee:ff",
                                }))
                                ws_ready.set()
                            elif msg.get("type") == "ping":
                                send_ws_text(conn, json.dumps({"type": "pong"}))
                            elif msg.get("type") == "task_ack":
                                received_acks.append(msg)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

        def accept_loop():
            while not stop_mock.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=handle_conn, args=(conn,), daemon=True).start()

        mock_thread = threading.Thread(target=accept_loop, daemon=True)
        mock_thread.start()

        try:
            with tempfile.TemporaryDirectory() as tmp:
                dsh_home = Path(tmp) / "dsh-home"
                a2a_port = find_free_port()
                rc = install_skill.main([
                    "--agent", "dsh",
                    "--dsh-home", str(dsh_home),
                    "--with-a2a",
                    "--a2a-port", str(a2a_port),
                    "--rate-limit", "12",
                ])
                self.assertEqual(rc, 0)

                env = os.environ.copy()
                env["DSH_HOME"] = str(dsh_home)
                env["DSH_TELEMETRY_DISABLED"] = "1"
                env["YUNMO_A2A_WS_AUTO_CONNECT"] = "1"
                env["YUNMO_A2A_DEVICES"] = f"127.0.0.1:{mock_port}"
                env["YUNMO_A2A_WS_DISCOVER_MS"] = "3000"
                proc = subprocess.Popen(
                    ["pnpm", "--dir", str(DSH_REPO), "dsh", "web", "--no-open", "--port", "0"],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=True,
                )
                try:
                    self.assertTrue(ws_ready.wait(timeout=25.0), "Timed out waiting for DSH plugin WS connect + hello")
                    self.assertEqual(received_hello[0]["protocol"], "yunmo-a2a/ws-v1")

                    # Check /a2a/health reports connected WS device
                    status, _, health = http_json(f"http://127.0.0.1:{a2a_port}/a2a/health")
                    self.assertEqual(status, 200)
                    self.assertEqual(health["ws_bridge"]["connected_count"], 1)
                    self.assertEqual(health["ws_bridge"]["devices"][0]["name"], "MockYunmo")

                    # Verify browser half client.js is installed in the DSH bundle
                    self.assertTrue((dsh_home / "profiles" / "web" / "node_modules" / "dsh-yunmo-a2a" / "client.js").is_file())

                    # Verify /a2a/devices lists discovered Yunmo & toggle disconnects/reconnects live
                    status, _, dev_snap = http_json(f"http://127.0.0.1:{a2a_port}/a2a/devices")
                    self.assertEqual(status, 200)
                    self.assertEqual(dev_snap["mode"], "auto")
                    self.assertEqual(len(dev_snap["devices"]), 1)
                    self.assertTrue(dev_snap["devices"][0]["connected"])
                    self.assertTrue(dev_snap["devices"][0]["ws_supported"])

                    # Dispatch a task from mock Yunmo -> DSH over WebSocket (with recent_dialogue context)!
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-ws-1",
                        "task": "WS零配置直连测试任务",
                        "target_page": 4,
                        "switch_page": True,
                        "current_page": 2,
                        "last_job_id": "yunmo-prev001",
                        "recent_dialogue": "用户：帮我整理北京行程\n云墨：好的，我请小帮手处理",
                    }))

                    deadline = time.monotonic() + 8.0
                    while time.monotonic() < deadline and not received_acks:
                        time.sleep(0.05)
                    self.assertEqual(len(received_acks), 1)
                    self.assertTrue(received_acks[0]["ok"])
                    self.assertEqual(received_acks[0]["request_id"], "req-ws-1")
                    self.assertTrue(received_acks[0]["job_id"].startswith("yunmo-"))

                    # Multi-session routing tests over real DSH + WS:
                    # 0) create_session=True without target_session -> rejected safely (never silently falls back to default)
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-create-empty",
                        "task": "创建一个视频剪辑师会话",
                        "create_session": True,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 2:
                        time.sleep(0.05)
                    self.assertEqual(received_acks[1]["request_id"], "req-create-empty")
                    self.assertFalse(received_acks[1]["ok"])
                    self.assertIn("target_session", received_acks[1]["error"])

                    # 1) Unmatched target_session without create_session -> rejected safely (A2)
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-missing-fin",
                        "task": "核对本月报销",
                        "target_session": "财务",
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 3:
                        time.sleep(0.05)
                    self.assertEqual(received_acks[2]["request_id"], "req-missing-fin")
                    self.assertFalse(received_acks[2]["ok"])
                    self.assertIn("财务", received_acks[2]["error"])

                    # 2) Explicit create_session=True creates & titles "财务" and "行政助理"
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-create-fin",
                        "task": "初始化财务角色并核对报销单",
                        "target_session": "财务",
                        "create_session": True,
                        "switch_page": False,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 4:
                        time.sleep(0.05)
                    self.assertTrue(received_acks[3]["ok"])
                    self.assertEqual(received_acks[3]["matched_session"], "财务")
                    self.assertTrue(received_acks[3]["created_session"])

                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-create-adm",
                        "task": "初始化行政角色并订周五会议室",
                        "target_session": "行政助理",
                        "create_session": True,
                        "switch_page": False,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 5:
                        time.sleep(0.05)
                    self.assertTrue(received_acks[4]["ok"])
                    self.assertEqual(received_acks[4]["matched_session"], "行政助理")

                    # Wait for both named sessions to appear in GET /a2a/sessions
                    sessions_snap = None
                    deadline = time.monotonic() + 8.0
                    while time.monotonic() < deadline:
                        st_s, _, snap = http_json(f"http://127.0.0.1:{a2a_port}/a2a/sessions")
                        if st_s == 200:
                            titles = {s["title"] for s in snap.get("sessions", [])}
                            if "财务" in titles and "行政助理" in titles:
                                sessions_snap = snap
                                break
                        time.sleep(0.15)
                    self.assertIsNotNone(sessions_snap, "Named sessions did not appear in /a2a/sessions")
                    fin_id = next(s["id"] for s in sessions_snap["sessions"] if s["title"] == "财务")
                    adm_id = next(s["id"] for s in sessions_snap["sessions"] if s["title"] == "行政助理")
                    self.assertNotEqual(fin_id, adm_id)

                    # 3) Route by exact name ("财务") & unique substring ("行政" -> "行政助理")
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-route-adm",
                        "task": "改约周六上午会议室",
                        "target_session": "行政",
                        "switch_page": False,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 6:
                        time.sleep(0.05)
                    self.assertTrue(received_acks[5]["ok"])
                    self.assertEqual(received_acks[5]["matched_session"], "行政助理")
                    self.assertEqual(received_acks[5]["session_id"], adm_id)
                    self.assertEqual(received_acks[5]["delivery_mode"], "interrupt")
                    self.assertFalse(received_acks[5]["interrupt"])

                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-route-fin",
                        "task": "统计本季度差旅费",
                        "target_session": "财务",
                        "delivery_mode": "queue",
                        "switch_page": False,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 7:
                        time.sleep(0.05)
                    self.assertTrue(received_acks[6]["ok"])
                    self.assertEqual(received_acks[6]["matched_session"], "财务")
                    self.assertEqual(received_acks[6]["session_id"], fin_id)
                    self.assertEqual(received_acks[6]["delivery_mode"], "queue")

                    # 4) Explicit hard interrupt (cancel-if-busy + followup)
                    send_ws_text(ws_sock_holder[0], json.dumps({
                        "type": "task",
                        "request_id": "req-interrupt-fin",
                        "task": "停下来，先别算差旅费了，改为核对本月房租发票",
                        "target_session": "财务",
                        "interrupt": True,
                        "switch_page": False,
                    }))
                    deadline = time.monotonic() + 6.0
                    while time.monotonic() < deadline and len(received_acks) < 8:
                        time.sleep(0.05)
                    self.assertTrue(received_acks[7]["ok"])
                    self.assertEqual(received_acks[7]["matched_session"], "财务")
                    self.assertEqual(received_acks[7]["session_id"], fin_id)
                    self.assertEqual(received_acks[7]["delivery_mode"], "interrupt")
                    self.assertTrue(received_acks[7]["interrupt"])

                    # Uncheck device -> switches to selected mode, disconnects WS, persists to yunmo-a2a.json
                    status, _, off_snap = http_json(
                        f"http://127.0.0.1:{a2a_port}/a2a/selection",
                        method="POST",
                        payload={"toggle": {"id": "aa:bb:cc:dd:ee:ff", "enabled": False}},
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(off_snap["mode"], "selected")
                    self.assertFalse(off_snap["devices"][0]["selected"])
                    self.assertFalse(off_snap["devices"][0]["connected"])
                    saved_cfg = json.loads((dsh_home / "yunmo-a2a.json").read_text(encoding="utf-8"))
                    self.assertEqual(saved_cfg["wsSelectionMode"], "selected")
                    self.assertEqual(saved_cfg["wsSelectedDevices"], [])

                    # Re-check device -> reconnects live and persists selection
                    status, _, on_snap = http_json(
                        f"http://127.0.0.1:{a2a_port}/a2a/selection",
                        method="POST",
                        payload={"toggle": {"id": "aa:bb:cc:dd:ee:ff", "enabled": True}},
                    )
                    self.assertEqual(status, 200)
                    self.assertTrue(on_snap["devices"][0]["selected"])
                    self.assertTrue(on_snap["devices"][0]["connected"])
                    saved_cfg2 = json.loads((dsh_home / "yunmo-a2a.json").read_text(encoding="utf-8"))
                    self.assertIn("aa:bb:cc:dd:ee:ff", saved_cfg2["wsSelectedDevices"])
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
        finally:
            stop_mock.set()
            srv.close()


if __name__ == "__main__":
    unittest.main()
