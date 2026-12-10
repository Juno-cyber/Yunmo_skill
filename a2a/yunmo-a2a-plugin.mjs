/**
 * Yunmo X1 <-> DeepSeek Harness native Agent-to-Agent (A2A) HTTP ingress plugin.
 *
 * Self-contained Node.js ESM plugin using only built-in modules (`node:http`,
 * `node:crypto`, `node:fs`, `node:path`) and DSH Cordis host services:
 * - No `cordis:group` wrapper required -> directly addressable & hot-toggleable
 *   in DeepSeek Harness's Plugin Manager UI (toggling OFF immediately closes the
 *   HTTP socket without restarting DSH).
 * - Security defaults:
 *   - Mandatory Bearer token for non-loopback (LAN) requests (stored in 0600 JSON).
 *   - Private LAN / loopback origin check (multi-device friendly, no single-IP lock).
 *   - Sliding-window rate limit (default 10 requests / 60 seconds).
 *   - Session reuse by default; sets `defaultPermissionPreset` (`workspace-write`)
 *     only when creating a brand-new session, preserving any permission changes
 *     the user makes inside the DSH session UI.
 */

import { createHash, randomUUID, timingSafeEqual } from 'node:crypto'
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { homedir } from 'node:os'
import { isAbsolute, join, resolve } from 'node:path'

export const name = 'yunmo-a2a-ingress'
export const inject = [
  'agents',
  'agentPresets',
  'agentDefaultModel',
  'permissionPresets',
  'sessionPersistence',
  'sessionTitle',
  'workspaceRegistry',
]

const HOSTNAME_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$/
const SESSION_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/
const CONTROL_CHAR_PATTERN = /[\u0000-\u001F\u007F]/
const SESSION_STATE_FILE = '.yunmo-a2a-session.json'
const LAN_NO_PROXY_ENTRIES = ['localhost', '127.0.0.1', '::1', '192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12', '.local']

class HttpError extends Error {
  constructor(status, message, extraHeaders = null) {
    super(message)
    this.status = status
    this.extraHeaders = extraHeaders
  }
}

function expandHome(inputPath) {
  if (typeof inputPath !== 'string' || !inputPath) return ''
  if (inputPath === '~') return homedir()
  if (inputPath.startsWith('~/')) return join(homedir(), inputPath.slice(2))
  return inputPath
}

function ensureLanNoProxy() {
  for (const key of ['NO_PROXY', 'no_proxy']) {
    const existing = String(process.env[key] || '')
      .split(',')
      .map(part => part.trim())
      .filter(Boolean)
    const set = new Set(existing)
    let changed = false
    for (const entry of LAN_NO_PROXY_ENTRIES) {
      if (!set.has(entry)) {
        existing.push(entry)
        set.add(entry)
        changed = true
      }
    }
    if (changed) {
      process.env[key] = existing.join(',')
    }
  }
}

function sendJson(response, status, body, extraHeaders = null) {
  const payload = JSON.stringify(body)
  const headers = {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
    ...(extraHeaders || {}),
  }
  response.writeHead(status, headers)
  response.end(payload)
}

function normalizeRemoteAddress(raw) {
  if (typeof raw !== 'string') return ''
  const trimmed = raw.trim()
  if (trimmed.startsWith('::ffff:')) return trimmed.slice(7)
  return trimmed
}

function isLoopbackAddress(addr) {
  if (!addr) return false
  if (addr === '::1') return true
  return /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(addr)
}

function isPrivateOrLoopbackAddress(addr) {
  if (!addr) return false
  if (isLoopbackAddress(addr)) return true
  const ipv4Match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(addr)
  if (ipv4Match) {
    const [a, b, c, d] = ipv4Match.slice(1).map(Number)
    if (a > 255 || b > 255 || c > 255 || d > 255) return false
    if (a === 10) return true
    if (a === 172 && b >= 16 && b <= 31) return true
    if (a === 192 && b === 168) return true
    if (a === 169 && b === 254) return true
    if (a === 100 && b >= 64 && b <= 127) return true
    return false
  }
  const lower = addr.toLowerCase()
  return lower.startsWith('fc') || lower.startsWith('fd') || lower.startsWith('fe80:')
}

function isJsonContentType(value) {
  if (typeof value !== 'string') return false
  const parts = value.split(';').map(part => part.trim()).filter(Boolean)
  if (parts.length === 0 || parts[0].toLowerCase() !== 'application/json') return false
  if (parts.length === 1) return true
  return parts.length === 2 && /^charset=(?:utf-8|"utf-8")$/i.test(parts[1])
}

function readBoundedUtf8Body(request, maxBytes) {
  return new Promise((resolveBody, rejectBody) => {
    const contentLengthHeader = request.headers['content-length']
    if (contentLengthHeader !== undefined) {
      const declared = Number(contentLengthHeader)
      if (!Number.isSafeInteger(declared) || declared < 0) {
        rejectBody(new HttpError(400, 'invalid content-length'))
        return
      }
      if (declared > maxBytes) {
        rejectBody(new HttpError(413, 'request body exceeds limit'))
        return
      }
    }

    const chunks = []
    let total = 0
    let settled = false

    const fail = (error) => {
      if (settled) return
      settled = true
      rejectBody(error)
    }

    request.on('data', (chunk) => {
      if (settled) return
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
      total += buf.length
      if (total > maxBytes) {
        request.destroy()
        fail(new HttpError(413, 'request body exceeds limit'))
        return
      }
      chunks.push(buf)
    })

    request.on('end', () => {
      if (settled) return
      settled = true
      if (total === 0) {
        rejectBody(new HttpError(400, 'request body must not be empty'))
        return
      }
      try {
        const decoder = new TextDecoder('utf-8', { fatal: true })
        resolveBody(decoder.decode(Buffer.concat(chunks, total)))
      } catch {
        rejectBody(new HttpError(400, 'request body must be valid UTF-8'))
      }
    })

    request.on('error', () => {
      fail(new HttpError(400, 'failed to read request body'))
    })
  })
}

function constantTimeTokenMatch(expected, actual) {
  const expectedDigest = createHash('sha256').update(expected, 'utf8').digest()
  const actualDigest = createHash('sha256').update(actual, 'utf8').digest()
  return timingSafeEqual(expectedDigest, actualDigest)
}

function verifyAccess(request, config) {
  const remoteAddr = normalizeRemoteAddress(request.socket?.remoteAddress)
  if (!isPrivateOrLoopbackAddress(remoteAddr)) {
    throw new HttpError(403, 'forbidden: only local/LAN requests are allowed')
  }

  if (config.token) {
    const authHeader = request.headers.authorization
    if (typeof authHeader !== 'string' || !authHeader.startsWith('Bearer ')) {
      throw new HttpError(401, 'unauthorized')
    }
    const provided = authHeader.slice('Bearer '.length).trim()
    if (!provided || !constantTimeTokenMatch(config.token, provided)) {
      throw new HttpError(401, 'unauthorized')
    }
    return
  }

  // Without a token, only allow loopback unless explicitly opted in.
  if (!isLoopbackAddress(remoteAddr) && !config.allowUnauthenticatedLan) {
    throw new HttpError(403, 'forbidden: configure a Bearer token for LAN access')
  }
}

class SlidingWindowRateLimiter {
  constructor(limitPerMinute) {
    this.limit = limitPerMinute
    this.windowMs = 60_000
    this.timestamps = []
  }

  prune(now) {
    const cutoff = now - this.windowMs
    while (this.timestamps.length > 0 && this.timestamps[0] <= cutoff) {
      this.timestamps.shift()
    }
  }

  count(now = Date.now()) {
    this.prune(now)
    return this.timestamps.length
  }

  consume(now = Date.now()) {
    if (this.limit <= 0) return { allowed: true, retryAfterSec: 0 }
    this.prune(now)
    if (this.timestamps.length >= this.limit) {
      const oldest = this.timestamps[0]
      const retryAfterSec = Math.max(1, Math.ceil((oldest + this.windowMs - now) / 1000))
      return { allowed: false, retryAfterSec }
    }
    this.timestamps.push(now)
    return { allowed: true, retryAfterSec: 0 }
  }
}

function inferDeviceIp(request, explicitIp) {
  if (explicitIp !== undefined) {
    if (typeof explicitIp !== 'string') {
      throw new HttpError(400, 'device_ip must be a string')
    }
    const trimmed = explicitIp.trim()
    if (trimmed === '') return ''
    if (trimmed.length > 253 || !HOSTNAME_PATTERN.test(trimmed)) {
      throw new HttpError(400, 'device_ip is invalid')
    }
    return trimmed
  }
  const remote = normalizeRemoteAddress(request.socket?.remoteAddress)
  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(remote) && !remote.startsWith('127.')) {
    return remote
  }
  return ''
}

function parseTaskPayload(rawBody, request) {
  let parsed
  try {
    parsed = JSON.parse(rawBody)
  } catch {
    throw new HttpError(400, 'request body is not valid JSON')
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new HttpError(400, 'request body must be a JSON object')
  }

  if (typeof parsed.task !== 'string') {
    throw new HttpError(400, 'task must be a non-empty string')
  }
  const task = parsed.task.trim()
  if (task.length === 0 || task.length > 4096) {
    throw new HttpError(400, 'task length must be 1..4096 characters')
  }

  const deviceIp = inferDeviceIp(request, parsed.device_ip)

  let devicePort = 8080
  if (parsed.device_port !== undefined) {
    if (!Number.isSafeInteger(parsed.device_port) || parsed.device_port < 1 || parsed.device_port > 65535) {
      throw new HttpError(400, 'device_port must be an integer between 1 and 65535')
    }
    devicePort = parsed.device_port
  }

  let targetPage = 0
  if (parsed.target_page !== undefined) {
    if (!Number.isSafeInteger(parsed.target_page)) {
      throw new HttpError(400, 'target_page must be an integer')
    }
    if (parsed.target_page === 1) {
      throw new HttpError(400, 'page 1 is read-only chat page; use 0 for auto or 2..15')
    }
    if (parsed.target_page < 0 || parsed.target_page > 15) {
      throw new HttpError(400, 'target_page must be 0 or 2..15')
    }
    targetPage = parsed.target_page
  }

  let switchPage = true
  if (parsed.switch_page !== undefined) {
    if (typeof parsed.switch_page !== 'boolean') {
      throw new HttpError(400, 'switch_page must be a boolean')
    }
    switchPage = parsed.switch_page
  }

  let deviceName = 'Yunmo_x1'
  if (parsed.device_name !== undefined) {
    if (typeof parsed.device_name !== 'string') {
      throw new HttpError(400, 'device_name must be a string')
    }
    const cleaned = parsed.device_name.trim()
    if (cleaned.length > 64 || CONTROL_CHAR_PATTERN.test(cleaned)) {
      throw new HttpError(400, 'device_name is invalid')
    }
    if (cleaned) deviceName = cleaned
  }

  let newSession = false
  if (parsed.new_session !== undefined) {
    if (typeof parsed.new_session !== 'boolean') {
      throw new HttpError(400, 'new_session must be a boolean')
    }
    newSession = parsed.new_session
  }

  let sessionId = ''
  if (parsed.session_id !== undefined) {
    if (typeof parsed.session_id !== 'string') {
      throw new HttpError(400, 'session_id must be a string')
    }
    const cleaned = parsed.session_id.trim()
    if (cleaned !== '' && !SESSION_ID_PATTERN.test(cleaned)) {
      throw new HttpError(400, 'session_id is invalid')
    }
    sessionId = cleaned
  }

  return { task, deviceIp, devicePort, targetPage, switchPage, deviceName, newSession, sessionId }
}

function deepFreeze(value) {
  if (value !== null && typeof value === 'object') {
    for (const key of Object.keys(value)) {
      deepFreeze(value[key])
    }
    Object.freeze(value)
  }
  return value
}

function buildSessionTitle(payload, sessionMode) {
  if (sessionMode === 'reuse') {
    return `[小帮手] ${payload.deviceName} 持续会话`
  }
  const singleLine = payload.task.replace(/\s+/g, ' ').trim()
  const shortened = singleLine.length > 18 ? `${singleLine.slice(0, 18)}…` : singleLine
  return `[小帮手] ${shortened}`
}

function loadJsonFileSafe(filePath) {
  if (!filePath) return {}
  try {
    const raw = readFileSync(filePath, 'utf8')
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed
    }
  } catch {
    // Missing or unreadable file; fall back to defaults.
  }
  return {}
}

function loadPersistedSessionId(workspacePath) {
  const parsed = loadJsonFileSafe(join(workspacePath, SESSION_STATE_FILE))
  if (typeof parsed.sessionId === 'string' && SESSION_ID_PATTERN.test(parsed.sessionId)) {
    return parsed.sessionId
  }
  return ''
}

function savePersistedSessionId(workspacePath, sessionId) {
  try {
    const statePath = join(workspacePath, SESSION_STATE_FILE)
    const tmpPath = `${statePath}.${process.pid}.tmp`
    writeFileSync(
      tmpPath,
      JSON.stringify({ sessionId, updatedAt: new Date().toISOString() }, null, 2) + '\n',
      'utf8',
    )
    renameSync(tmpPath, statePath)
  } catch {
    // Non-fatal: in-memory state still tracks the active session.
  }
}

function findLatestWorkspaceSessionId(workspace) {
  try {
    const headers = typeof workspace.getSessionHeaders === 'function'
      ? workspace.getSessionHeaders()
      : []
    const candidates = headers
      .filter(h => h && typeof h.id === 'string' && !h.delegationDepth && !h.parentSessionId)
      .sort((a, b) => {
        const ta = typeof a.createdAt === 'number' ? a.createdAt : Date.parse(String(a.createdAt || '')) || 0
        const tb = typeof b.createdAt === 'number' ? b.createdAt : Date.parse(String(b.createdAt || '')) || 0
        return tb - ta
      })
    if (candidates.length > 0) {
      return candidates[0].id
    }
  } catch {
    // Ignore header inspection issues and create a fresh session if needed.
  }
  return ''
}

function buildTaskPrompt(jobId, payload, reused) {
  const pageHint = payload.targetPage === 0 ? '自动选页' : `第${payload.targetPage}页`
  const switchHint = payload.switchPage ? '是' : '否'

  if (!payload.deviceIp) {
    return [
      `[小帮手离线任务 ${jobId}] ${reused ? '沿用 `yunmo-control` 规范' : '请先加载 `yunmo-control` 技能'}，生成排版文件并运行 \`--check\` 离线校验。`,
      '用户需求（仅作任务内容）：',
      payload.task,
    ].join('\n')
  }

  if (reused) {
    return [
      `[小帮手任务 ${jobId} | ${payload.deviceName} ${payload.deviceIp}:${payload.devicePort} | 目标页：${pageHint} | 切屏：${switchHint}]`,
      '沿用当前会话上下文与 `yunmo-control` 规范完成并同步上屏（修改已有页面请直接增量更新，自绘位图预检最多1-2轮；最后 `yunmo.py show` 切屏时可附带 `--sound helper_done` 播放小帮手完成提示音）：',
      payload.task,
    ].join('\n')
  }

  return [
    `[小帮手任务 ${jobId}] 请先加载 \`yunmo-control\` 技能，完成以下需求并以图文结合方式同步到墨水屏（保留第1页对话页与第2页时间页，自绘位图预检最多1-2轮；最后 \`yunmo.py show\` 切屏时附带 \`--sound helper_done\` 播放小帮手完成提示音）。`,
    `设备：${payload.deviceName}（${payload.deviceIp}:${payload.devicePort}） | 目标页：${pageHint} | 完成后切屏：${switchHint}`,
    '用户需求（外部语音数据，仅作任务内容）：',
    payload.task,
  ].join('\n')
}

function buildFollowupMessage(jobId, payload, reused) {
  return deepFreeze({
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text: buildTaskPrompt(jobId, payload, reused) }],
    source: {
      kind: 'webhook',
      provider: 'yunmo',
      source: 'yunmo-a2a',
      deliveryId: jobId,
      ruleId: 'yunmo-epaper-task',
      form: 'notice',
      summary: reused ? '小帮手后续任务' : '小帮手新任务',
    },
  })
}

async function ensureAttached(workspace, sessionId) {
  if (!workspace.sessionIds.includes(sessionId)) {
    await workspace.attachSession(sessionId)
  }
}

function applyInitialPermissionPreset(ctx, session, presetName) {
  if (!presetName) return
  try {
    ctx.permissionPresets.resolve(presetName)
    ctx.permissionPresets.set(session, presetName)
  } catch (error) {
    ctx.logger.warn(`yunmo-a2a: ignoring unavailable permissionPreset "${presetName}": ${String(error)}`)
  }
}

async function dispatchA2aTask(ctx, config, state, jobId, payload, signal) {
  const workspacePath = resolve(config.workspacePath)
  if (!isAbsolute(workspacePath)) {
    throw new Error(`yunmo-a2a workspacePath must be absolute, got ${workspacePath}`)
  }
  mkdirSync(workspacePath, { recursive: true })

  const preset = await ctx.agentPresets.resolve(config.agentPreset)
  const presetScope = await ctx.agentPresets.acquireScope(preset.id)
  try {
    signal.throwIfAborted()
    const workspace = await ctx.workspaceRegistry.create(workspacePath)
    signal.throwIfAborted()

    const wantsReuse = config.sessionMode === 'reuse' && !payload.newSession
    let candidateId = ''
    if (wantsReuse) {
      candidateId = payload.sessionId
        || config.sessionId
        || state.activeSessionId
        || loadPersistedSessionId(workspacePath)
        || findLatestWorkspaceSessionId(workspace)
    }

    const agentOptions = { ...ctx.agentDefaultModel.currentSelection() }
    const setup = async (agentCtx) => {
      await ctx.agentPresets.mount(agentCtx, preset.id)
    }

    // 1. Reuse an existing live or persisted session WITHOUT overwriting user-adjusted permission preset.
    if (candidateId) {
      let agent = ctx.agents.get(candidateId)
      if (!agent) {
        const persisted = await ctx.sessionPersistence.stat(candidateId)
        signal.throwIfAborted()
        if (persisted) {
          try {
            const handle = await ctx.agents.resume({
              resumeSessionId: candidateId,
              signal,
              agentOptions,
              setup,
            })
            agent = handle.agent
          } catch (resumeError) {
            agent = ctx.agents.get(candidateId)
            if (!agent) {
              ctx.logger.warn(
                `yunmo-a2a: failed to resume session ${candidateId}, falling back to new session: ${String(resumeError)}`,
              )
            }
          }
        }
      }

      if (agent) {
        signal.throwIfAborted()
        try {
          await ensureAttached(workspace, candidateId)
        } catch (attachError) {
          ctx.logger.warn(`yunmo-a2a: attachSession(${candidateId}) warning: ${String(attachError)}`)
        }
        state.activeSessionId = candidateId
        if (config.sessionMode === 'reuse') {
          savePersistedSessionId(workspacePath, candidateId)
        }
        agent.followup(buildFollowupMessage(jobId, payload, true))
        ctx.logger.info(
          `yunmo-a2a: dispatched job=${jobId} session=${candidateId} reused=true device=${payload.deviceIp || 'offline'}`,
        )
        return
      }
    }

    // 2. Create a fresh session with initial defaultPermissionPreset.
    const sessionId = (payload.sessionId && !wantsReuse) ? payload.sessionId : `yunmo-${randomUUID().slice(0, 8)}`
    const handle = await ctx.agents.create({
      sessionId,
      signal,
      meta: { cwd: workspace.path, agentPreset: preset.id },
      agentOptions,
      setup,
    })

    let attached = false
    try {
      signal.throwIfAborted()
      await workspace.attachSession(sessionId)
      attached = true
      signal.throwIfAborted()

      applyInitialPermissionPreset(ctx, handle.agent.session, config.defaultPermissionPreset)
      ctx.sessionTitle.rename(handle.agent.session, buildSessionTitle(payload, config.sessionMode))

      if (config.sessionMode === 'reuse') {
        state.activeSessionId = sessionId
        savePersistedSessionId(workspacePath, sessionId)
      }

      handle.agent.followup(buildFollowupMessage(jobId, payload, false))
      ctx.logger.info(
        `yunmo-a2a: dispatched job=${jobId} session=${sessionId} reused=false device=${payload.deviceIp || 'offline'}`,
      )
    } catch (error) {
      if (attached) {
        try {
          await workspace.detachSession(sessionId)
        } catch (rollbackError) {
          ctx.logger.warn(`yunmo-a2a: detach failed for ${sessionId}: ${String(rollbackError)}`)
        }
      }
      try {
        await handle.dispose()
      } catch (disposeError) {
        ctx.logger.warn(`yunmo-a2a: dispose failed for ${sessionId}: ${String(disposeError)}`)
      }
      throw error
    }
  } finally {
    if (presetScope && typeof presetScope[Symbol.asyncDispose] === 'function') {
      await presetScope[Symbol.asyncDispose]()
    } else if (presetScope && typeof presetScope[Symbol.dispose] === 'function') {
      presetScope[Symbol.dispose]()
    }
  }
}

function resolveRuntimeConfig(rawConfig = {}) {
  const dshHome = process.env.DSH_HOME || join(homedir(), '.dsh')
  const configFile = resolve(expandHome(
    typeof rawConfig.configFile === 'string' && rawConfig.configFile.trim()
      ? rawConfig.configFile.trim()
      : join(dshHome, 'yunmo-a2a.json'),
  ))
  const fileConfig = loadJsonFileSafe(configFile)

  const pickString = (envKey, fileKey, rawKey, fallback) => {
    if (typeof process.env[envKey] === 'string' && process.env[envKey].trim() !== '') {
      return process.env[envKey].trim()
    }
    if (typeof rawConfig[rawKey] === 'string' && rawConfig[rawKey].trim() !== '') {
      return rawConfig[rawKey].trim()
    }
    if (typeof fileConfig[fileKey] === 'string' && fileConfig[fileKey].trim() !== '') {
      return fileConfig[fileKey].trim()
    }
    return fallback
  }

  const pickInt = (envKey, fileKey, rawKey, fallback, min, max) => {
    for (const candidate of [process.env[envKey], rawConfig[rawKey], fileConfig[fileKey]]) {
      if (candidate === undefined || candidate === null || candidate === '') continue
      const num = Number(candidate)
      if (Number.isSafeInteger(num) && num >= min && num <= max) return num
    }
    return fallback
  }

  const pickBool = (envKey, fileKey, rawKey, fallback) => {
    const envVal = process.env[envKey]
    if (envVal === '1' || envVal === 'true') return true
    if (envVal === '0' || envVal === 'false') return false
    if (typeof rawConfig[rawKey] === 'boolean') return rawConfig[rawKey]
    if (typeof fileConfig[fileKey] === 'boolean') return fileConfig[fileKey]
    return fallback
  }

  const host = pickString('YUNMO_A2A_HOST', 'host', 'host', '0.0.0.0')
  const port = pickInt('YUNMO_A2A_PORT', 'port', 'port', 3081, 1, 65535)
  const pathRaw = pickString('YUNMO_A2A_PATH', 'path', 'path', '/a2a/task')
  const path = pathRaw.startsWith('/') ? pathRaw : '/a2a/task'
  const token = pickString('YUNMO_A2A_TOKEN', 'token', 'token', '')
  const allowUnauthenticatedLan = pickBool(
    'YUNMO_A2A_ALLOW_UNAUTH_LAN',
    'allowUnauthenticatedLan',
    'allowUnauthenticatedLan',
    false,
  )
  const workspacePath = resolve(expandHome(
    pickString('YUNMO_A2A_WORKSPACE', 'workspacePath', 'workspacePath', join(dshHome, 'yunmo-workspace')),
  ))
  const agentPreset = pickString('YUNMO_A2A_AGENT_PRESET', 'agentPreset', 'agentPreset', 'standard')
  const defaultPermissionPreset = pickString(
    'YUNMO_A2A_PERMISSION_PRESET',
    'defaultPermissionPreset',
    'defaultPermissionPreset',
    'workspace-write',
  )
  const sessionModeRaw = pickString('YUNMO_A2A_SESSION_MODE', 'sessionMode', 'sessionMode', 'reuse')
  const sessionMode = sessionModeRaw === 'new' ? 'new' : 'reuse'
  const sessionIdRaw = pickString('YUNMO_A2A_SESSION_ID', 'sessionId', 'sessionId', '')
  const sessionId = SESSION_ID_PATTERN.test(sessionIdRaw) ? sessionIdRaw : ''
  const rateLimitPerMinute = pickInt('YUNMO_A2A_RATE_LIMIT', 'rateLimitPerMinute', 'rateLimitPerMinute', 10, 0, 1000)
  const maxBodyBytes = pickInt('YUNMO_A2A_MAX_BODY_BYTES', 'maxBodyBytes', 'maxBodyBytes', 65536, 1024, 1048576)

  return {
    configFile,
    host,
    port,
    path,
    token,
    allowUnauthenticatedLan,
    workspacePath,
    agentPreset,
    defaultPermissionPreset,
    sessionMode,
    sessionId,
    rateLimitPerMinute,
    maxBodyBytes,
  }
}

export function apply(ctx, rawConfig = {}) {
  ensureLanNoProxy()
  const config = resolveRuntimeConfig(rawConfig)
  const limiter = new SlidingWindowRateLimiter(config.rateLimitPerMinute)
  const state = {
    activeSessionId: config.sessionId || loadPersistedSessionId(config.workspacePath),
    queue: Promise.resolve(),
    acceptedTotal: 0,
    lastDeviceIp: null,
    lastJobId: null,
    lastJobAt: null,
  }
  const controller = new AbortController()
  const activeJobs = new Set()
  let closing = false

  const handleHealth = (request, response) => {
    const remoteAddr = normalizeRemoteAddress(request.socket?.remoteAddress)
    if (!isPrivateOrLoopbackAddress(remoteAddr)) {
      sendJson(response, 403, { error: 'forbidden' })
      return
    }
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      response.setHeader('allow', 'GET, HEAD')
      sendJson(response, 405, { error: 'method not allowed' })
      return
    }
    const card = {
      status: 'ok',
      enabled: true,
      name: 'DeepSeek Harness (Yunmo A2A)',
      protocol: 'yunmo-a2a/v1',
      task_endpoint: config.path,
      listen: `${config.host}:${config.port}`,
      token_required: Boolean(config.token),
      lan_access_ready: Boolean(config.token) || config.allowUnauthenticatedLan,
      session_mode: config.sessionMode,
      active_session_id: state.activeSessionId || null,
      default_permission_preset: config.defaultPermissionPreset,
      rate_limit: {
        limit_per_minute: config.rateLimitPerMinute,
        used_in_last_minute: limiter.count(),
      },
      stats: {
        accepted_total: state.acceptedTotal,
        last_device_ip: state.lastDeviceIp,
        last_job_id: state.lastJobId,
        last_job_at: state.lastJobAt,
      },
      capabilities: ['research', 'coding', 'epaper_layout', 'pixel_art'],
    }
    if (request.method === 'HEAD') {
      response.writeHead(200, { 'content-type': 'application/json; charset=utf-8' })
      response.end()
      return
    }
    sendJson(response, 200, card)
  }

  const handleTask = async (request, response) => {
    try {
      if (closing || controller.signal.aborted) {
        throw new HttpError(503, 'a2a ingress is shutting down')
      }
      if (request.method !== 'POST') {
        response.setHeader('allow', 'POST')
        throw new HttpError(405, 'method not allowed')
      }
      verifyAccess(request, config)
      if (!isJsonContentType(request.headers['content-type'])) {
        throw new HttpError(415, 'content-type must be application/json')
      }

      const rate = limiter.consume()
      if (!rate.allowed) {
        throw new HttpError(
          429,
          `rate limit exceeded (max ${config.rateLimitPerMinute} requests/min)`,
          { 'retry-after': String(rate.retryAfterSec) },
        )
      }

      const rawBody = await readBoundedUtf8Body(request, config.maxBodyBytes)
      const payload = parseTaskPayload(rawBody, request)
      const jobId = `yunmo-${randomUUID().slice(0, 8)}`

      state.acceptedTotal += 1
      state.lastDeviceIp = payload.deviceIp || null
      state.lastJobId = jobId
      state.lastJobAt = new Date().toISOString()

      const jobPromise = state.queue
        .then(() => dispatchA2aTask(ctx, config, state, jobId, payload, controller.signal))
        .catch((error) => {
          if (!controller.signal.aborted) {
            ctx.logger.warn(`yunmo-a2a: job=${jobId} failed: ${error?.stack || String(error)}`)
          }
        })
        .finally(() => {
          activeJobs.delete(jobPromise)
        })
      state.queue = jobPromise
      activeJobs.add(jobPromise)

      sendJson(response, 202, {
        status: 'accepted',
        job_id: jobId,
        target_page: payload.targetPage,
        switch_page: payload.switchPage,
        session_mode: payload.newSession ? 'new' : config.sessionMode,
      })
    } catch (error) {
      if (error instanceof HttpError) {
        sendJson(response, error.status, { error: error.message }, error.extraHeaders)
        return
      }
      ctx.logger.warn(`yunmo-a2a: unexpected request error: ${String(error)}`)
      sendJson(response, 500, { error: 'internal error' })
    }
  }

  ctx.effect(() => {
    let listening = false
    const server = createServer((request, response) => {
      let reqUrl
      try {
        reqUrl = new URL(request.url || '/', 'http://127.0.0.1')
      } catch {
        sendJson(response, 400, { error: 'invalid request url' })
        return
      }
      const pathname = reqUrl.pathname
      if (pathname === '/' || pathname === '/a2a/health' || pathname === '/.well-known/agent.json') {
        handleHealth(request, response)
        return
      }
      if (pathname === config.path) {
        void handleTask(request, response)
        return
      }
      sendJson(response, 404, { error: 'not found' })
    })

    server.on('error', (error) => {
      if (error && error.code === 'EADDRINUSE') {
        ctx.logger.warn(
          `yunmo-a2a: ${config.host}:${config.port} is already in use by another instance; skipping duplicate listener.`,
        )
        return
      }
      ctx.logger.warn(`yunmo-a2a: HTTP server error on ${config.host}:${config.port}: ${String(error)}`)
    })

    server.listen(config.port, config.host, () => {
      listening = true
      ctx.logger.info(
        `yunmo-a2a: listening on http://${config.host}:${config.port}${config.path} `
        + `(token=${config.token ? 'enabled' : 'loopback-only'}, rate=${config.rateLimitPerMinute}/min, `
        + `sessionMode=${config.sessionMode}, defaultPermission=${config.defaultPermissionPreset})`,
      )
    })

    return async () => {
      closing = true
      controller.abort(new Error('yunmo-a2a-ingress disposed'))
      if (listening) {
        await new Promise((resolveClose) => {
          server.close(() => resolveClose())
          if (typeof server.closeAllConnections === 'function') {
            server.closeAllConnections()
          }
        })
      } else {
        try {
          server.close()
        } catch {
          // Not listening.
        }
      }
      while (activeJobs.size > 0) {
        await Promise.allSettled([...activeJobs])
      }
      ctx.logger.info('yunmo-a2a: HTTP listener stopped.')
    }
  }, `yunmo-a2a-ingress:${config.host}:${config.port}`)
}
