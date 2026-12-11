/**
 * Browser configuration UI for `dsh-yunmo-a2a` inside DeepSeek Harness (DSH).
 * Mounts directly into DSH's Plugins detail page, plugin row configuration,
 * and Settings dialog so users can scan LAN Yunmo devices and toggle which
 * devices enable the XiaoBangShou helper without editing JSON files.
 */
;(() => {
const YUNMO_STYLE_ID = 'dsh-yunmo-a2a-style'
const YUNMO_CSS = `
/* Hide the raw file:// code source path and redundant single-component rows block only on dsh-yunmo-a2a's detail page. */
[data-plugin-detail="dsh-yunmo-a2a"] [data-plugin-source] dl > div:first-child,
[data-plugin-detail="dsh-yunmo-a2a"] [data-plugin-rows] {
  display: none;
}
.ym-model-tag {
  font-size: 11px;
  font-weight: 500;
  opacity: 0.62;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid color-mix(in srgb, currentColor 14%, transparent);
  background: color-mix(in srgb, currentColor 4%, transparent);
}
.ym-trigger {
  border-radius: 9px;
  background: var(--dsw-alias-turn-trigger-bg, color-mix(in srgb, currentColor 4.5%, transparent));
  border: 1px solid color-mix(in srgb, currentColor 9%, transparent);
  margin: 4px 0;
  overflow: hidden;
}
.ym-trigger-header {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 12.5px;
  cursor: pointer;
  text-align: left;
}
.ym-trigger-header:hover {
  background: color-mix(in srgb, currentColor 4%, transparent);
}
.ym-trigger-title {
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.ym-trigger-device {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 500;
  color: #15803d;
  border: 1px solid color-mix(in srgb, #16a34a 35%, transparent);
  background: color-mix(in srgb, #16a34a 11%, transparent);
}
@media (prefers-color-scheme: dark) {
  .ym-trigger-device {
    color: #4ade80;
  }
}
.ym-trigger-time {
  margin-left: auto;
  font-size: 11.5px;
  opacity: 0.58;
}
.ym-trigger-chevron {
  font-size: 10px;
  opacity: 0.58;
  transition: transform 120ms ease;
}
.ym-trigger-chevron[data-open="true"] {
  transform: rotate(180deg);
}
.ym-trigger-body {
  padding: 8px 12px 10px;
  border-top: 1px solid color-mix(in srgb, currentColor 8%, transparent);
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ym-trigger-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11.5px;
  opacity: 0.72;
}
.ym-trigger-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  line-height: 1.5;
}
.ym-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, currentColor 12%, transparent);
  background: color-mix(in srgb, currentColor 2.5%, transparent);
}
.ym-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.ym-title-wrap {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ym-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.35;
}
.ym-subtitle {
  margin: 0;
  font-size: 12px;
  opacity: 0.68;
  line-height: 1.4;
}
.ym-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ym-btn {
  appearance: none;
  border: 1px solid color-mix(in srgb, currentColor 18%, transparent);
  background: color-mix(in srgb, currentColor 5%, transparent);
  color: inherit;
  border-radius: 7px;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background 120ms ease, border-color 120ms ease, opacity 120ms ease;
}
.ym-btn:hover:not(:disabled) {
  background: color-mix(in srgb, currentColor 10%, transparent);
  border-color: color-mix(in srgb, currentColor 28%, transparent);
}
.ym-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
.ym-btn-primary {
  border-color: color-mix(in srgb, #2563eb 55%, transparent);
  background: color-mix(in srgb, #2563eb 14%, transparent);
}
.ym-btn-primary:hover:not(:disabled) {
  background: color-mix(in srgb, #2563eb 22%, transparent);
}
.ym-mode-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: color-mix(in srgb, currentColor 3.5%, transparent);
  font-size: 12px;
}
.ym-mode-label {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  user-select: none;
}
.ym-mode-hint {
  opacity: 0.65;
  font-size: 11.5px;
}
.ym-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ym-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid color-mix(in srgb, currentColor 11%, transparent);
  background: color-mix(in srgb, currentColor 2%, transparent);
}
.ym-item[data-connected="true"] {
  border-color: color-mix(in srgb, #16a34a 38%, transparent);
  background: color-mix(in srgb, #16a34a 6%, transparent);
}
.ym-item-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.ym-item-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.ym-item-name {
  font-size: 13px;
  font-weight: 600;
}
.ym-item-meta {
  font-size: 11.5px;
  opacity: 0.68;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.ym-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
  border: 1px solid color-mix(in srgb, currentColor 14%, transparent);
  opacity: 0.85;
}
.ym-pill-online {
  color: #15803d;
  border-color: color-mix(in srgb, #16a34a 35%, transparent);
  background: color-mix(in srgb, #16a34a 12%, transparent);
  opacity: 1;
}
@media (prefers-color-scheme: dark) {
  .ym-pill-online {
    color: #4ade80;
  }
}
.ym-pill-warn {
  color: #b45309;
  border-color: color-mix(in srgb, #d97706 35%, transparent);
  background: color-mix(in srgb, #d97706 10%, transparent);
}
.ym-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.ym-switch {
  position: relative;
  display: inline-flex;
  align-items: center;
  width: 38px;
  height: 22px;
  padding: 2px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, currentColor 22%, transparent);
  background: color-mix(in srgb, currentColor 12%, transparent);
  cursor: pointer;
  flex-shrink: 0;
  transition: background 140ms ease, border-color 140ms ease;
}
.ym-switch[aria-checked="true"] {
  background: #16a34a;
  border-color: #16a34a;
}
.ym-switch:disabled {
  opacity: 0.5;
  cursor: default;
}
.ym-switch-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
  transform: translateX(0);
  transition: transform 140ms ease;
}
.ym-switch[aria-checked="true"] .ym-switch-thumb {
  transform: translateX(16px);
}
.ym-empty {
  padding: 16px 12px;
  text-align: center;
  font-size: 12.5px;
  opacity: 0.68;
  border-radius: 8px;
  border: 1px dashed color-mix(in srgb, currentColor 16%, transparent);
}
.ym-add-form {
  display: flex;
  gap: 8px;
  align-items: center;
}
.ym-input {
  flex: 1;
  min-width: 0;
  padding: 5px 10px;
  border-radius: 7px;
  border: 1px solid color-mix(in srgb, currentColor 18%, transparent);
  background: transparent;
  color: inherit;
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.ym-notice {
  font-size: 12px;
  padding: 6px 10px;
  border-radius: 7px;
  background: color-mix(in srgb, currentColor 5%, transparent);
}
.ym-notice-error {
  color: #dc2626;
  background: color-mix(in srgb, #dc2626 10%, transparent);
}
.ym-detail-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
  border: 1px solid color-mix(in srgb, currentColor 16%, transparent);
}
.ym-detail-badge[data-online="true"] {
  color: #15803d;
  border-color: color-mix(in srgb, #16a34a 38%, transparent);
  background: color-mix(in srgb, #16a34a 12%, transparent);
}
@media (prefers-color-scheme: dark) {
  .ym-detail-badge[data-online="true"] {
    color: #4ade80;
  }
}
`

function mountYunmoStylesheet() {
  if (typeof document === 'undefined' || !document.head) return () => {}
  let styleEl = document.getElementById(YUNMO_STYLE_ID)
  if (!styleEl) {
    styleEl = document.createElement('style')
    styleEl.id = YUNMO_STYLE_ID
    styleEl.setAttribute('data-yunmo-a2a-style', 'true')
    document.head.appendChild(styleEl)
  }
  if (styleEl.textContent !== YUNMO_CSS) {
    styleEl.textContent = YUNMO_CSS
  }
  return () => {
    const current = document.getElementById(YUNMO_STYLE_ID)
    if (current && current.parentNode) current.parentNode.removeChild(current)
  }
}

window.__ModuleLoader__.load({
  id: 'dsh-yunmo-a2a',
  meta() {
    return {
      stylesheets: {
        'yunmo-a2a.css': {
          text: () => YUNMO_CSS,
        },
      },
    }
  },
  factory(require) {
    const React = require('react')

    const API_DEVICES = 'yunmo-a2a/devices'
    const API_SCAN = 'yunmo-a2a/scan'
    const API_SELECTION = 'yunmo-a2a/selection'

    async function apiJson(url, options = {}) {
      const res = await fetch(url, {
        credentials: 'same-origin',
        ...options,
        headers: {
          ...(options.body ? { 'content-type': 'application/json' } : {}),
          ...(options.headers || {}),
        },
      })
      let data = null
      try {
        data = await res.json()
      } catch {
        data = null
      }
      if (!res.ok) {
        throw new Error((data && data.error) || `HTTP ${res.status}`)
      }
      return data
    }

    // Shared in-memory store so badge + config section stay in sync without redundant requests.
    const listeners = new Set()
    let storeState = {
      loaded: false,
      scanning: false,
      busy: false,
      error: '',
      message: '',
      snapshot: {
        mode: 'auto',
        ws_auto_connect: true,
        selected: [],
        manual_hosts: [],
        scanning: false,
        last_scan_at: null,
        connected_count: 0,
        devices: [],
      },
    }

    function setStore(patch) {
      storeState = { ...storeState, ...patch }
      for (const listener of listeners) listener()
    }

    async function refreshDevices(silent = false) {
      try {
        const snapshot = await apiJson(API_DEVICES)
        const clearStaleEmpty =
          Array.isArray(snapshot.devices) && snapshot.devices.length > 0 && storeState.message.includes('发现 0 台')
        setStore({
          loaded: true,
          snapshot,
          ...(clearStaleEmpty ? { message: '' } : {}),
          ...(silent ? {} : { error: '' }),
        })
      } catch (err) {
        if (!silent) setStore({ loaded: true, error: String(err?.message || err) })
      }
    }

    async function scanLan(extraHost = '') {
      setStore({ scanning: true, error: '', message: '' })
      try {
        const init = extraHost
          ? { method: 'POST', body: JSON.stringify({ host: extraHost }) }
          : { method: 'POST' }
        const snapshot = await apiJson(API_SCAN, init)
        setStore({
          loaded: true,
          scanning: false,
          snapshot,
          error: '',
          message: extraHost
            ? `已检测并添加 ${extraHost}`
            : `扫描完成，发现 ${snapshot.devices.length} 台云墨设备`,
        })
        return true
      } catch (err) {
        setStore({ scanning: false, error: String(err?.message || err) })
        return false
      }
    }

    async function updateSelection(payload) {
      setStore({ busy: true, error: '', message: '' })
      try {
        const snapshot = await apiJson(API_SELECTION, {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        setStore({ loaded: true, busy: false, snapshot, error: '' })
      } catch (err) {
        setStore({ busy: false, error: String(err?.message || err) })
      }
    }

    function useYunmoStore() {
      const [, forceRender] = React.useState(0)
      React.useEffect(() => {
        const onChange = () => forceRender(v => v + 1)
        listeners.add(onChange)
        if (!storeState.loaded) {
          void refreshDevices(true)
        }
        const timer = setInterval(() => {
          void refreshDevices(true)
        }, 5000)
        return () => {
          listeners.delete(onChange)
          clearInterval(timer)
        }
      }, [])
      return storeState
    }

    function YunmoBadge({ t }) {
      const state = useYunmoStore()
      const count = state.snapshot.connected_count || 0
      return React.createElement(
        'span',
        {
          className: 'ym-detail-badge',
          'data-yunmo-badge': '',
          'data-online': count > 0 ? 'true' : 'false',
        },
        React.createElement('span', { className: 'ym-dot' }),
        count > 0 ? t('badgeOnline').replace('{count}', String(count)) : t('badgeOffline'),
      )
    }

    function YunmoDeviceManager({ t }) {
      const state = useYunmoStore()
      const [manualIp, setManualIp] = React.useState('')
      const { snapshot, scanning, busy, error, message } = state
      const devices = Array.isArray(snapshot.devices) ? snapshot.devices : []
      const isAuto = snapshot.mode === 'auto'

      const onAddManual = async (event) => {
        event.preventDefault()
        const trimmed = manualIp.trim()
        if (!trimmed) return
        const ok = await scanLan(trimmed)
        if (ok) setManualIp('')
      }

      return React.createElement(
        'section',
        {
          className: 'ym-panel',
          'data-yunmo-config': '',
          'aria-label': t('sectionTitle'),
        },
        // Header
        React.createElement(
          'div',
          { className: 'ym-header' },
          React.createElement(
            'div',
            { className: 'ym-title-wrap' },
            React.createElement('h4', { className: 'ym-title' }, t('sectionTitle')),
            React.createElement('p', { className: 'ym-subtitle' }, t('sectionDesc')),
          ),
          React.createElement(
            'div',
            { className: 'ym-actions' },
            React.createElement(
              'button',
              {
                type: 'button',
                className: 'ym-btn ym-btn-primary',
                disabled: scanning || busy,
                'data-yunmo-scan': '',
                onClick: () => void scanLan(),
              },
              scanning ? t('scanning') : t('scanBtn'),
            ),
          ),
        ),

        // Auto-connect-all mode switch
        React.createElement(
          'div',
          { className: 'ym-mode-row' },
          React.createElement(
            'label',
            { className: 'ym-mode-label' },
            React.createElement('input', {
              type: 'checkbox',
              checked: isAuto,
              disabled: busy,
              'data-yunmo-auto-mode': '',
              onChange: (e) => void updateSelection({ mode: e.target.checked ? 'auto' : 'selected' }),
            }),
            React.createElement('span', null, t('autoModeLabel')),
          ),
          React.createElement(
            'span',
            { className: 'ym-mode-hint' },
            isAuto ? t('autoModeHintOn') : t('autoModeHintOff'),
          ),
        ),

        // Status / Error message
        error
          ? React.createElement('div', { className: 'ym-notice ym-notice-error', role: 'alert' }, error)
          : (message ? React.createElement('div', { className: 'ym-notice', role: 'status' }, message) : null),

        // Device list
        devices.length === 0
          ? React.createElement('div', { className: 'ym-empty' }, scanning ? t('scanning') : t('emptyHint'))
          : React.createElement(
            'ul',
            { className: 'ym-list', 'data-yunmo-device-list': '' },
            devices.map((dev) => {
              const statusPill = dev.connected
                ? React.createElement(
                  'span',
                  { className: 'ym-pill ym-pill-online' },
                  React.createElement('span', { className: 'ym-dot' }),
                  t('statusConnected'),
                )
                : (!dev.ws_supported
                  ? React.createElement('span', { className: 'ym-pill ym-pill-warn' }, t('statusLegacy'))
                  : (dev.selected
                    ? React.createElement('span', { className: 'ym-pill' }, t('statusConnecting'))
                    : React.createElement('span', { className: 'ym-pill' }, t('statusDisabled'))))

              const displayName = dev.display_name || dev.name || 'Yunmo_x1'
              const modelName = dev.model || ''
              const metaParts = []
              if (dev.ip) metaParts.push(dev.ip)
              if (dev.version) metaParts.push(`v${dev.version}`)

              return React.createElement(
                'li',
                {
                  key: dev.id,
                  className: 'ym-item',
                  'data-yunmo-device': dev.id,
                  'data-connected': dev.connected ? 'true' : 'false',
                },
                React.createElement(
                  'div',
                  { className: 'ym-item-info' },
                  React.createElement(
                    'div',
                    { className: 'ym-item-top' },
                    React.createElement('span', { className: 'ym-item-name' }, displayName),
                    modelName ? React.createElement('span', { className: 'ym-model-tag' }, modelName) : null,
                    statusPill,
                  ),
                  React.createElement('span', { className: 'ym-item-meta' }, metaParts.join(' · ')),
                ),
                React.createElement(
                  'button',
                  {
                    type: 'button',
                    role: 'switch',
                    className: 'ym-switch',
                    'aria-checked': dev.selected ? 'true' : 'false',
                    'aria-label': `${t('toggleHelper')} ${displayName}`,
                    disabled: busy,
                    onClick: () => void updateSelection({ toggle: { id: dev.id, enabled: !dev.selected } }),
                  },
                  React.createElement('span', { className: 'ym-switch-thumb' }),
                ),
              )
            }),
          ),

        // Manual IP fallback form
        React.createElement(
          'form',
          { className: 'ym-add-form', onSubmit: onAddManual },
          React.createElement('input', {
            type: 'text',
            className: 'ym-input',
            value: manualIp,
            placeholder: t('manualPlaceholder'),
            'aria-label': t('manualPlaceholder'),
            onChange: (e) => setManualIp(e.target.value),
          }),
          React.createElement(
            'button',
            {
              type: 'submit',
              className: 'ym-btn',
              disabled: scanning || busy || !manualIp.trim(),
            },
            t('manualAddBtn'),
          ),
        ),
      )
    }

    return {
      inject: ['slots', 'locale'],
      apply(ctx) {
        ctx.effect(() => mountYunmoStylesheet())
        ctx.effect(() => ctx.locale.register('yunmoA2a', {
          zh: {
            settingsLabel: '云墨小帮手',
            configSummary: '扫描并点选支持小帮手功能的云墨设备',
            sectionTitle: '云墨设备协同列表',
            sectionDesc: '扫描局域网内的云墨，点选开启后自动建立零配置直连，无需填写电脑 IP 或令牌。',
            scanBtn: '扫描云墨',
            scanning: '正在扫描局域网云墨...',
            autoModeLabel: '自动连接全部发现的云墨',
            autoModeHintOn: '当前为全自动模式；关闭任意一台开关将自动切换为按勾选连接',
            autoModeHintOff: '当前仅连接下方已开启开关的云墨设备',
            emptyHint: '暂未发现云墨设备，请确认云墨与电脑在同一 Wi-Fi 后点击「扫描云墨」',
            statusConnected: '已直连',
            statusConnecting: '正在连接',
            statusDisabled: '未开启',
            statusLegacy: '固件版本较旧',
            toggleHelper: '启用小帮手协同',
            manualPlaceholder: '未扫到？输入云墨局域网 IP（如 192.168.1.2）',
            manualAddBtn: '检测并添加',
            badgeOnline: '已直连 {count} 台云墨',
            badgeOffline: '未连接云墨',
          },
          en: {
            settingsLabel: 'Yunmo Helper',
            configSummary: 'Scan and choose which Yunmo devices connect to the local helper',
            sectionTitle: 'Yunmo Devices',
            sectionDesc: 'Scan LAN Yunmo devices and toggle which ones connect automatically via WebSocket.',
            scanBtn: 'Scan Yunmo',
            scanning: 'Scanning LAN for Yunmo...',
            autoModeLabel: 'Auto-connect all discovered Yunmo devices',
            autoModeHintOn: 'Auto mode active; toggling any device switches to per-device selection',
            autoModeHintOff: 'Only checked Yunmo devices below will connect',
            emptyHint: 'No Yunmo devices found yet. Ensure same Wi-Fi and click Scan Yunmo.',
            statusConnected: 'Connected',
            statusConnecting: 'Connecting',
            statusDisabled: 'Off',
            statusLegacy: 'Older firmware',
            toggleHelper: 'Enable helper for',
            manualPlaceholder: 'Manual Yunmo IP (e.g. 192.168.1.2)',
            manualAddBtn: 'Probe & Add',
            badgeOnline: '{count} Yunmo online',
            badgeOffline: 'No Yunmo connected',
          },
        }))

        const isMine = (subject) =>
          (subject.kind === 'bundle' || subject.kind === 'row') && subject.pkg.name === 'dsh-yunmo-a2a'

        ctx.slots.inject('plugins.detail.badge', () => ctx.slots.register({
          name: 'plugins.detail.badge',
          id: 'dsh-yunmo-a2a',
          locale: 'yunmoA2a',
        }, ({ t, subject }) => (isMine(subject) ? React.createElement(YunmoBadge, { t }) : null)))

        ctx.slots.inject('plugins.bundle.config', () => ctx.slots.register({
          name: 'plugins.bundle.config',
          key: 'dsh-yunmo-a2a',
          locale: 'yunmoA2a',
        }, ({ t, view }) => (view === 'summary'
          ? t('configSummary')
          : React.createElement(YunmoDeviceManager, { t }))))

        ctx.slots.inject('settings.section', () => ctx.slots.register({
          name: 'settings.section',
          id: 'dsh-yunmo-a2a',
          label: '云墨小帮手',
          locale: 'yunmoA2a',
        }, ({ t }) => React.createElement(YunmoDeviceManager, { t })))

        // Enrich DSH's chat "收到外部事件" turn-trigger header with the source Yunmo device name + model.
        function formatClock(ms) {
          const d = new Date(ms || Date.now())
          if (Number.isNaN(d.getTime())) return ''
          const hh = String(d.getHours()).padStart(2, '0')
          const mm = String(d.getMinutes()).padStart(2, '0')
          return `${hh}:${mm}`
        }

        function triggerLabelForSource(source) {
          const kind = source && typeof source.kind === 'string' ? source.kind : ''
          switch (kind) {
            case 'webhook':
              return source.provider === 'github' ? '收到 GitHub 事件' : '收到外部事件'
            case 'schedule': return '自动化任务'
            case 'goal': return '继续执行目标'
            case 'agent-message': return '收到任务消息'
            case 'team-message': return '收到团队消息'
            case 'subagent-settled': return '子任务状态更新'
            case 'tool-jobs': return '后台任务状态更新'
            case 'cordis-host-runner': return '插件状态更新'
            default: return '收到执行请求'
          }
        }

        function YunmoAwareTurnTrigger({ node }) {
          const [open, setOpen] = React.useState(false)
          const data = (node && node.data) || {}
          const source = data.source && typeof data.source === 'object' ? data.source : {}
          const contentBlocks = Array.isArray(data.content) ? data.content : []
          const fullText = contentBlocks
            .filter(b => b && b.type === 'text' && typeof b.text === 'string')
            .map(b => b.text)
            .join('')

          if (source.kind === 'retry' && contentBlocks.length === 0) {
            return React.createElement(
              'div',
              { className: 'ym-trigger', 'data-generation-continuation': '' },
              React.createElement('div', { className: 'ym-trigger-header' }, '已请求继续生成'),
            )
          }

          const isYunmo = source.kind === 'webhook' && (source.provider === 'yunmo' || source.source === 'yunmo-a2a')
          const deviceName = typeof source.deviceName === 'string' && source.deviceName.trim()
            ? source.deviceName.trim()
            : ''
          const deviceModel = typeof source.deviceModel === 'string' && source.deviceModel.trim()
            ? source.deviceModel.trim()
            : ''
          const deviceIp = typeof source.deviceIp === 'string' && source.deviceIp.trim()
            ? source.deviceIp.trim()
            : ''
          const titleText = triggerLabelForSource(source)
          const clock = formatClock(data.time)

          return React.createElement(
            'section',
            { className: 'ym-trigger', 'data-turn-trigger': '', ...(isYunmo ? { 'data-yunmo-trigger': deviceName || 'yunmo' } : {}) },
            React.createElement(
              'button',
              {
                type: 'button',
                className: 'ym-trigger-header',
                'aria-expanded': open,
                onClick: () => setOpen(v => !v),
              },
              React.createElement(
                'span',
                { className: 'ym-trigger-title' },
                titleText,
                isYunmo && deviceName
                  ? React.createElement(
                    'span',
                    { className: 'ym-trigger-device' },
                    `云墨 · ${deviceName}`,
                    deviceModel && deviceModel !== deviceName
                      ? React.createElement('span', { style: { opacity: 0.7, fontSize: '10.5px' } }, deviceModel)
                      : null,
                  )
                  : null,
              ),
              clock ? React.createElement('time', { className: 'ym-trigger-time' }, clock) : null,
              React.createElement('span', { className: 'ym-trigger-chevron', 'data-open': open ? 'true' : 'false' }, '▾'),
            ),
            open
              ? React.createElement(
                'div',
                { className: 'ym-trigger-body' },
                isYunmo && (deviceName || deviceIp)
                  ? React.createElement(
                    'div',
                    { className: 'ym-trigger-meta' },
                    deviceName ? React.createElement('span', null, `设备：${deviceName}${deviceModel ? ` (${deviceModel})` : ''}`) : null,
                    deviceIp ? React.createElement('span', null, `IP：${deviceIp}`) : null,
                  )
                  : null,
                fullText ? React.createElement('pre', { className: 'ym-trigger-text' }, fullText) : null,
              )
              : null,
          )
        }

        ctx.slots.inject('conversation.chat.node', () => ctx.slots.register({
          name: 'conversation.chat.node',
          key: 'turn-trigger',
          priority: -10,
          locale: 'yunmoA2a',
        }, YunmoAwareTurnTrigger))
      },
    }
  },
})
})()
