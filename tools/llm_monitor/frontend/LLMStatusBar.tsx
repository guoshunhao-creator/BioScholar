/**
 * LLM 状态监控栏 — 自包含 React 组件（inline styles 版，无 Tailwind 依赖）
 *
 * 依赖：仅 React
 *
 * 用法：
 *   import LLMStatusBar from 'path/to/llm_monitor/frontend/LLMStatusBar.tsx'
 *   <LLMStatusBar />
 *   <LLMStatusBar apiBase="/custom/llm" locale="en" />
 */

import { useState, useEffect, useCallback, useRef } from 'react'

// ── 内部类型 ──────────────────────────────────────────

interface LLMStatus {
  status: 'online' | 'offline'
  model?: string
  base_url?: string
  error?: string
  device?: string
  gpu_memory?: string
  can_restart?: boolean
}

// ── 内部 API ─────────────────────────────────────────

async function fetchLLMStatus(apiBase: string, headers?: Record<string, string>): Promise<LLMStatus> {
  const resp = await fetch(`${apiBase}/status`, { headers })
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  return resp.json() as Promise<LLMStatus>
}

async function postLLMRestart(apiBase: string, headers?: Record<string, string>): Promise<{ message: string }> {
  const resp = await fetch(`${apiBase}/restart`, { method: 'POST', headers })
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  return resp.json() as Promise<{ message: string }>
}

// ── 常量 ─────────────────────────────────────────────

const POLL_NORMAL = 60_000
const POLL_RECOVERY = 8_000

// ── 国际化 ───────────────────────────────────────────

type Locale = 'zh' | 'en'

const i18n: Record<Locale, Record<string, string>> = {
  zh: {
    restarting: '正在重启 LLM 服务...',
    online: 'LLM 在线',
    offline: 'LLM 离线',
    backendError: '无法连接后端',
    restart: '重启',
    refresh: '刷新状态',
  },
  en: {
    restarting: 'Restarting LLM service...',
    online: 'LLM Online',
    offline: 'LLM Offline',
    backendError: 'Backend unreachable',
    restart: 'Restart',
    refresh: 'Refresh status',
  },
}

// ── Props ────────────────────────────────────────────

interface LLMStatusBarProps {
  /** 返回请求头（如登录令牌） */
  getHeaders?: () => Record<string, string>
  apiBase?: string
  locale?: Locale
}

// ── 样式 ─────────────────────────────────────────────

const baseBar: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '4px 16px',
  fontSize: 12,
  flexShrink: 0,
  transition: 'background-color 0.2s',
  borderBottom: '1px solid',
}

const onlineBar: React.CSSProperties = {
  ...baseBar,
  background: '#ecfdf5',
  color: '#047857',
  borderBottomColor: '#d1fae5',
}

const offlineBar: React.CSSProperties = {
  ...baseBar,
  background: '#fef2f2',
  color: '#b91c1c',
  borderBottomColor: '#fecaca',
}

const dot = (color: string, pulse?: boolean): React.CSSProperties => ({
  display: 'inline-block',
  width: 8,
  height: 8,
  borderRadius: '50%',
  backgroundColor: color,
  flexShrink: 0,
  animation: pulse ? 'llm-pulse 1.5s ease-in-out infinite' : undefined,
})

const leftGroup: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  minWidth: 0,
}

const rightGroup: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  flexShrink: 0,
  marginLeft: 8,
}

const restartBtn: React.CSSProperties = {
  padding: '2px 10px',
  borderRadius: 4,
  background: '#dc2626',
  color: '#fff',
  border: 'none',
  cursor: 'pointer',
  fontWeight: 600,
  fontSize: 12,
}

const refreshBtn: React.CSSProperties = {
  background: 'none',
  border: 'none',
  cursor: 'pointer',
  padding: 2,
  display: 'flex',
  opacity: 0.7,
  color: 'inherit',
}

const modelSpan: React.CSSProperties = { marginLeft: 6, opacity: 0.7 }
const gpuSpan: React.CSSProperties = { marginLeft: 6, opacity: 0.5 }
const errorSpan: React.CSSProperties = { marginLeft: 6, opacity: 0.6, fontWeight: 400 }
const truncate: React.CSSProperties = { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' as const }

// ── 组件 ─────────────────────────────────────────────

export default function LLMStatusBar({ apiBase = '/api/llm', locale = 'zh', getHeaders }: LLMStatusBarProps) {
  const t = i18n[locale]
  const [status, setStatus] = useState<LLMStatus | null>(null)
  const [restarting, setRestarting] = useState(false)

  const restartingRef = useRef(false)
  restartingRef.current = restarting

  // 追踪系统是否正在调用 LLM
  const busyRef = useRef(0)
  useEffect(() => {
    const onBusy = () => { busyRef.current++ }
    const onIdle = () => { busyRef.current = Math.max(0, busyRef.current - 1) }
    window.addEventListener('llm-monitor:busy', onBusy)
    window.addEventListener('llm-monitor:idle', onIdle)
    return () => {
      window.removeEventListener('llm-monitor:busy', onBusy)
      window.removeEventListener('llm-monitor:idle', onIdle)
    }
  }, [])

  const fetchOnce = useCallback(async () => {
    if (busyRef.current > 0) return
    try {
      const s = await fetchLLMStatus(apiBase, getHeaders?.())
      setStatus(s)
      if (restartingRef.current && s.status === 'online') {
        setRestarting(false)
      }
    } catch {
      setStatus({ status: 'offline', error: t.backendError })
    }
  }, [apiBase, locale, getHeaders])

  useEffect(() => {
    fetchOnce()
    const ms = restarting ? POLL_RECOVERY : POLL_NORMAL
    const id = setInterval(fetchOnce, ms)
    return () => clearInterval(id)
  }, [fetchOnce, restarting])

  const handleRestart = useCallback(async () => {
    setRestarting(true)
    try { await postLLMRestart(apiBase, getHeaders?.()) } catch { /* */ }
  }, [apiBase, getHeaders])

  if (!status) return null

  const isOnline = status.status === 'online'

  return (
    <>
      {/* 注入脉冲动画（仅一次） */}
      <style>{`@keyframes llm-pulse { 0%,100% { opacity:1 } 50% { opacity:.4 } }`}</style>
      <div style={isOnline ? onlineBar : offlineBar}>
        <div style={leftGroup}>
          <span style={dot(
            restarting ? '#fbbf24' : isOnline ? '#10b981' : '#ef4444',
            restarting,
          )} />

          {restarting ? (
            <span style={{ color: '#b45309' }}>{t.restarting}</span>
          ) : isOnline ? (
            <span style={truncate}>
              {t.online}
              {status.model && <span style={modelSpan}>({status.model})</span>}
              {status.gpu_memory && <span style={gpuSpan}>GPU {status.gpu_memory}</span>}
            </span>
          ) : (
            <span style={truncate}>
              {t.offline}
              {status.error && <span style={errorSpan}>— {status.error}</span>}
            </span>
          )}
        </div>

        <div style={rightGroup}>
          {!isOnline && !restarting && status?.can_restart !== false && (
            <button
              style={restartBtn}
              onClick={handleRestart}
              onMouseEnter={e => (e.currentTarget.style.background = '#b91c1c')}
              onMouseLeave={e => (e.currentTarget.style.background = '#dc2626')}
            >
              {t.restart}
            </button>
          )}
          <button
            style={{ ...refreshBtn, color: restarting ? '#f59e0b' : undefined }}
            onClick={fetchOnce}
            title={t.refresh}
          >
            <svg width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
          </button>
        </div>
      </div>
    </>
  )
}
