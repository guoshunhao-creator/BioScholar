import { useState, useRef } from 'react'
import type { SearchScope, SearchSort } from '../types'

const SCOPE_LABELS: Record<SearchScope, string> = {
  title: '仅标题',
  title_abstract: '标题和摘要',
  mesh: '标题、摘要和主题词（MeSH）',
  all: '所有元数据（含作者、单位等）',
}

const SORT_LABELS: Record<SearchSort, string> = {
  balanced: '综合（贴题 + 时间 + 期刊影响力）',
  date: '最新发表',
  impact: '期刊影响力',
  relevance: '与检索词的相关性',
}

interface Props {
  onSearch: (query: string, useAi: boolean) => void
  onStop: () => void
  loading: boolean
  scope: SearchScope
  onScopeChange: (scope: SearchScope) => void
  sort: SearchSort
  onSortChange: (sort: SearchSort) => void
}

export default function SearchBar({ onSearch, onStop, loading, scope, onScopeChange, sort, onSortChange }: Props) {
  const [query, setQuery] = useState('')
  // 输入法组合状态：compositionend 后短暂保持 true，防止紧随其后的 Enter 误触发检索
  const composingRef = useRef(false)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const handleSubmit = (useAi = false) => {
    if (!query.trim() || loading) return
    onSearch(query.trim(), useAi)
    setQuery('')
  }

  return (
    <>
    <div className="search-bar">
      <input
        value={query}
        onChange={e => setQuery(e.target.value)}
        onCompositionStart={() => {
          if (timerRef.current) clearTimeout(timerRef.current)
          composingRef.current = true
        }}
        onCompositionEnd={() => {
          // 延迟清除，确保 compositionend 后紧跟的 Enter keydown 仍被拦截
          if (timerRef.current) clearTimeout(timerRef.current)
          timerRef.current = setTimeout(() => { composingRef.current = false }, 300)
        }}
        onKeyDown={e => {
          if (e.key === 'Enter' && !composingRef.current) handleSubmit()
        }}
        placeholder="输入英文关键词（如: PD-L1 antibody）..."
        disabled={loading}
      />
      {loading ? (
        <button className="stop-btn" onClick={onStop}>停止</button>
      ) : (
        <>
          <button onClick={() => handleSubmit()} disabled={!query.trim()}>
            检索
          </button>
          <button
            className="ai-search-btn"
            onClick={() => handleSubmit(true)}
            disabled={!query.trim()}
            title="先用大模型把中文或自然语言转换为专业检索式，再检索"
          >
            AI 检索
          </button>
        </>
      )}
    </div>
    <label
      className="search-sort"
      title="关键词在哪些信息里查找；检索式中写了 [Title] 等标记的词以标记为准。bioRxiv 没有主题词，后三项都按标题和摘要检索"
    >
      检索范围
      <select value={scope} onChange={e => onScopeChange(e.target.value as SearchScope)} disabled={loading}>
        {Object.entries(SCOPE_LABELS).map(([k, v]) => (
          <option key={k} value={k}>{v}</option>
        ))}
      </select>
    </label>
    <label className="search-sort" title="命中较多时先获取哪些，也决定列表的排列次序；下次检索时生效">
      优先获取
      <select value={sort} onChange={e => onSortChange(e.target.value as SearchSort)} disabled={loading}>
        {Object.entries(SORT_LABELS).map(([k, v]) => (
          <option key={k} value={k}>{v}</option>
        ))}
      </select>
    </label>
    </>
  )
}
