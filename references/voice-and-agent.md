# Voice modes and local Agent API

Read this reference only for voice-mode configuration, Qwen realtime access,
scheduled tasks, memory, or session management. The examples use firmware
2.5.2.12. On older devices check returned capability fields before writing.

## Standard and Qwen realtime voice

Check `has_mic` and `audio_ready` in `health`. `has_mic` reports detection;
`audio_ready` determines whether to use voice on the device. If audio is not ready,
`GET /api/voice_config` returns only those two flags and configuration writes fail.
Canvas and LAN controls remain available.

When audio is ready, `GET /api/voice_config` returns the saved and running modes.
The response includes `revision`, `mode`, `active_mode`, `realtime_url`,
`realtime_model`, `realtime_voice`, `system_prompt`, `silence_ms`, `barge_in`,
`tools_enabled`, `api_key_set`, `restart_required`, and `storage_error`. It never
returns the API key.

Read with:

```bash
python3 scripts/yunmo.py DEVICE_IP voice-config
```

Writes are revisioned. Read first, put the latest integer `revision` and only the
fields being changed in a UTF-8 JSON file, then submit it:

```json
{"revision":12,"mode":"qwen","realtime_api_key":"USER_SECRET"}
```

```bash
python3 scripts/yunmo.py DEVICE_IP voice-config --config-file voice-patch.json
```

Do not place API keys in chat, command-line arguments, logs, templates, or the
repository. An empty `realtime_api_key` preserves the saved key; `null` clears
it. A stale revision is rejected. Save success means the next connection can use
the configuration; mode changes require a restart and the CLI never restarts the
device automatically. Restart to apply a change to `xiaozhi_full_duplex` as well.

For standard Xiaozhi full duplex, `xiaozhi_full_duplex` is the saved preference,
`xiaozhi_full_duplex_supported` is hardware/firmware support and
`active_xiaozhi_full_duplex` is the effective runtime state. Only offer to enable
the option when the support field is `true`. On 2.5.2.12 it defaults to on;
explicit saved preferences persist. To change it, send a boolean in the same
revisioned patch, for example `{"revision":12,"xiaozhi_full_duplex":false}`.
Read back the saved value after writing and check the active value after restart.
Qwen uses its separate `barge_in` setting.

Supported API mode values are `xiaozhi` (standard voice) and `qwen` (Qwen realtime).
The Qwen URL must be WSS,
at most 512 bytes, and must not contain a query string. New devices expose this
template until a real workspace is configured:

```text
wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime
```

Do not attempt to connect to the literal template. Selecting Qwen with a missing
URL or key is allowed for configuration but produces a device prompt instead of
a connection. Model and voice IDs must match the account's permissions; changing
only a URL does not adapt another vendor's event or audio protocol.

The `voice` command controls the standard voice WebSocket URL through
`/api/websocket_url`. Both voice modes still perform OTA checks while
preserving their saved voice configuration and ignoring OTA activation/voice
overrides. Voice configuration and the OTA address are independent.

## Local Agent management

`POST /api/agent` is a management API. A request without `--request-file` sends
`{"op":"get"}` and is read-only:

```bash
python3 scripts/yunmo.py DEVICE_IP agent
```

For an explicitly requested mutation, place the exact request in a JSON file:

```bash
python3 scripts/yunmo.py DEVICE_IP agent --request-file agent-request.json
```

Supported operations include `config`, `tasks`, `memory`, `session_clear`, and
`dream`. Read current state and revision before configuration writes. Do not
automatically retry an ambiguous task creation: list tasks first because the
request may already have succeeded. Task IDs must come from a fresh list.

Tasks require Qwen or Agent mode after restart. The firmware supports at most
eight tasks and requires a `task_type`:

- `reminder`: speak the supplied reminder, without tools.
- `search`: one bounded web search; `result_limit` is 1–3.
- `control`: one `volume` or `page` action with the exact saved value. On the
  2.5.2.12 X1 the volume range is 0–80.

The management API cannot grant arbitrary shell, HTTP, drawing, or remote-code
execution. Voice-driven canvas creation and element editing remain disabled;
use the manual page APIs in this skill. Memory changes and session clearing need
the user's specific request and should be read back after mutation.

`GET /api/agent/session_log?mode=pipeline|realtime` exports NDJSON and may contain
conversation history. Treat it as sensitive user data and do not collect or
transmit it unless the user requests that export.

## A2A dual-agent collaboration (`/api/a2a_result`)

When the desktop agent finishes or fails a task dispatched by Yunmo, report a concise
result back so Yunmo remembers the outcome across sleep/wake cycles (2-hour TTL,
persisted across reboots) and notifies the user appropriately:

```bash
# Read current A2A task ledger and quiet_hours flag
python3 scripts/yunmo.py DEVICE_IP a2a-status

# Silent or chime-only update (e.g. routine dashboard update)
python3 scripts/yunmo.py DEVICE_IP report \
  --job yunmo-1234abcd --status done --page 4 \
  --summary "已更新第4页北京3日行程卡片" --mode chime

# Proactive voice announcement with 15s follow-up listening window
python3 scripts/yunmo.py DEVICE_IP report \
  --job yunmo-1234abcd --session "财务" --status done --page 4 \
  --summary "北京3日行程已完成，覆盖故宫、长城与胡同美食" \
  --speak "北京三日行程卡片已经画好放在第4页了，需要我继续补充餐饮推荐吗？" \
  --mode speak --followup
```

Named multi-session routing (`~/.dsh/yunmo-workspace`):
- The DSH plugin syncs unarchived sessions in the Yunmo workspace (`~/.dsh/yunmo-workspace`)
  to Yunmo via `/ws/agent` (`sessions_sync`), so Yunmo knows named roles (e.g. `财务`, `行政`).
- Calling `remote.agent.dispatch` with `target_session` routes to that exact or uniquely
  matched session without altering the default XiaoBangShou session.
- If the requested session name is missing, DSH refuses with the list of available sessions
  (preventing ASR typos from spawning stray sessions) unless `create_session: true` is passed
  alongside a non-empty `target_session`.
- **Immediate delivery & mid-task interruption (`delivery_mode: "interrupt"` default)**:
  every voice instruction immediately opens its own visible turn via `agent.followup()`.
  If the target session is actively running (`agent.status !== "idle"`), the plugin calls
  `agent.cancel({ kind: "user" })` first and immediately latches `agent.followup()` behind it,
  so every message appears in chat and starts running right away instead of sitting hidden in
  `next-step` behind a slow tool call. Callers can still explicitly opt into
  `delivery_mode: "steer"` or `"queue"` if needed.

Notification tiers and safety rules enforced by firmware:
- `silent`: writes the 2-hour task ledger only; no sound.
- `chime`: writes the ledger and plays the `helper_done` chime when playback is idle.
- `speak`: injects into an active Qwen Realtime conversation if listening, or opens a
  proactive announcement turn when idle (`--followup` keeps listening for 15 seconds so
  the user can reply directly without repeating the wake word).
- **Busy deferral**: if Yunmo is speaking, connecting, or playing audio, the callback is
  queued (up to 120s) instead of interrupting ongoing speech.
- **Quiet hours (23:00–08:00 local time)**: any `speak` or `chime` callback is
  automatically downgraded to `silent`.
- **Deduplication**: reporting the same `job_id` twice never triggers duplicate audio.
