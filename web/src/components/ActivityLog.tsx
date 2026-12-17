import { useEffect, useRef } from 'react'
import type { LogEntry } from '../types'

interface Props {
  logs: LogEntry[]
  onClear: () => void
}

const LEVEL_LABELS: Record<string, string> = {
  info: 'INFO',
  success: 'OK',
  warning: 'WARN',
  error: 'ERR',
}

function formatTime(iso: string): string {
  const d = new Date(iso)
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

export default function ActivityLog({ logs, onClear }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [logs.length])

  return (
    <div className="activity-log">
      <div className="activity-log-header">
        <span className="activity-log-title">Console</span>
        {logs.length > 0 && (
          <button className="activity-log-clear" onClick={onClear}>清除</button>
        )}
      </div>
      <div className="activity-log-body">
        {logs.length === 0 ? (
          <div className="activity-log-empty">暂无日志</div>
        ) : (
          logs.map((log, i) => (
            <div key={i} className={`log-entry log-${log.level}`}>
              <span className="log-time">{formatTime(log.timestamp)}</span>
              <span className={`log-level log-level-${log.level}`}>
                [{LEVEL_LABELS[log.level] || log.level}]
              </span>
              <span className="log-message">{log.message}</span>
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  )
}
