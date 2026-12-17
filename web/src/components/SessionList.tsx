import { useState, useRef, useEffect } from 'react'
import type { SessionSummary } from '../types'

const VISIBILITY_LABELS: Record<string, string> = {
  private: '私有',
  team: '团队',
  company: '公司',
}

const VISIBILITY_CLASSES: Record<string, string> = {
  private: 'vis-private',
  team: 'vis-team',
  company: 'vis-company',
}

interface Props {
  sessions: SessionSummary[]
  activeId: string | null
  onSelect: (id: string) => void
  onNew: () => void
  onDelete: (id: string) => void
  onRename: (id: string, name: string) => void
  authEnabled?: boolean
  onVisibilityChange?: (id: string, visibility: string) => void
  userDepartmentId?: number | null
}

export default function SessionList({
  sessions, activeId, onSelect, onNew, onDelete, onRename,
  authEnabled, onVisibilityChange, userDepartmentId,
}: Props) {
  const [menuOpenId, setMenuOpenId] = useState<string | null>(null)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const menuRef = useRef<HTMLDivElement>(null)
  const renameInputRef = useRef<HTMLInputElement>(null)

  // 点击外部关闭菜单
  useEffect(() => {
    if (!menuOpenId) return
    const handleClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpenId(null)
      }
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [menuOpenId])

  // 重命名输入框自动聚焦
  useEffect(() => {
    if (renamingId) renameInputRef.current?.focus()
  }, [renamingId])

  const handleDelete = (s: SessionSummary) => {
    setMenuOpenId(null)
    const details = [
      `${s.query_count} 次搜索记录`,
      `${s.article_count} 篇文献列表`,
      s.has_analysis ? '综述报告' : '',
    ].filter(Boolean).join('、')
    const ok = window.confirm(
      `确定要删除会话「${s.name}」吗？\n\n以下数据将被永久删除：\n· ${details}\n\n此操作不可撤销。`
    )
    if (ok) onDelete(s.id)
  }

  const startRename = (s: SessionSummary) => {
    setMenuOpenId(null)
    setRenamingId(s.id)
    setRenameValue(s.name)
  }

  const commitRename = (id: string) => {
    const trimmed = renameValue.trim()
    if (trimmed && trimmed !== sessions.find(s => s.id === id)?.name) {
      onRename(id, trimmed)
    }
    setRenamingId(null)
  }

  return (
    <div className="session-list">
      <div className="session-list-header">
        <h3>文献搜索会话</h3>
        <button className="session-new-btn" onClick={onNew} title="新建会话">+</button>
      </div>
      <ul>
        {sessions.map(s => {
          const showVisibility = authEnabled && s.owner_name

          return (
            <li
              key={s.id}
              className={s.id === activeId ? 'active' : ''}
              onClick={() => onSelect(s.id)}
            >
              <div className="session-name-row">
                {renamingId === s.id ? (
                  <input
                    ref={renameInputRef}
                    className="session-rename-input"
                    value={renameValue}
                    onChange={e => setRenameValue(e.target.value)}
                    onBlur={() => commitRename(s.id)}
                    onKeyDown={e => {
                      if (e.key === 'Enter') commitRename(s.id)
                      if (e.key === 'Escape') setRenamingId(null)
                    }}
                    onClick={e => e.stopPropagation()}
                  />
                ) : (
                  <div className="session-name">{s.name}</div>
                )}
                <div className="session-row-actions">
                  {showVisibility && (
                    <select
                      className={`visibility-select ${VISIBILITY_CLASSES[s.visibility] || ''}`}
                      value={s.visibility}
                      onClick={e => e.stopPropagation()}
                      onChange={e => {
                        e.stopPropagation()
                        onVisibilityChange?.(s.id, e.target.value)
                      }}
                    >
                      <option value="private">{VISIBILITY_LABELS.private}</option>
                      <option value="team" disabled={!userDepartmentId}>{VISIBILITY_LABELS.team}</option>
                      <option value="company">{VISIBILITY_LABELS.company}</option>
                    </select>
                  )}
                  <div className="session-menu-wrapper" ref={menuOpenId === s.id ? menuRef : undefined}>
                    <button
                      className="session-menu-btn"
                      onClick={e => {
                        e.stopPropagation()
                        setMenuOpenId(menuOpenId === s.id ? null : s.id)
                      }}
                      title="更多操作"
                    >
                      &#x2026;
                    </button>
                    {menuOpenId === s.id && (
                      <div className="session-menu-dropdown">
                        <button onClick={e => { e.stopPropagation(); startRename(s) }}>
                          重命名
                        </button>
                        <button className="danger" onClick={e => { e.stopPropagation(); handleDelete(s) }}>
                          删除
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              </div>
              <div className="session-meta">
                {s.query_count} 次查询 · {s.article_count} 篇文献
                {s.has_analysis && ' · 已分析'}
                {showVisibility && s.owner_name && (
                  <span className="session-owner"> · {s.owner_name}</span>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
