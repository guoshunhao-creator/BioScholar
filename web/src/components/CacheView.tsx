import { useState, useEffect } from 'react'
import type { CachedArticle, CacheStats } from '../types'
import * as api from '../api'
import DownloadButton from './DownloadButton'

const SOURCE_LABELS: Record<string, string> = {
  pubmed: 'PubMed',
  biorxiv: 'bioRxiv',
  patentsview: 'Patent',
  uspto_odp: 'USPTO',
}

const SOURCE_COLORS: Record<string, string> = {
  pubmed: '#2196f3',
  biorxiv: '#e91e63',
  patentsview: '#ff9800',
  uspto_odp: '#9c27b0',
}

export default function CacheView() {
  const [stats, setStats] = useState<CacheStats | null>(null)
  const [articles, setArticles] = useState<CachedArticle[]>([])
  const [filterSession, setFilterSession] = useState<string>('')
  const [expandedSet, setExpandedSet] = useState<Set<number>>(new Set())

  useEffect(() => {
    api.getCacheStats().then(setStats)
  }, [])

  useEffect(() => {
    const session = filterSession || undefined
    api.getCacheArticles(session).then(setArticles)
  }, [filterSession])

  const toggle = (index: number) => {
    setExpandedSet(prev => {
      const next = new Set(prev)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
  }

  if (!stats) return <div className="cache-loading">加载中...</div>

  return (
    <div className="cache-view">
      <div className="cache-header">
        <h3>本地文献数据库</h3>
        <span className="cache-total">共 {stats.total} 篇文献</span>
      </div>

      {stats.sessions.length > 0 && (
        <div className="cache-filter">
          <label>按会话筛选: </label>
          <select
            value={filterSession}
            onChange={e => setFilterSession(e.target.value)}
          >
            <option value="">全部</option>
            {stats.sessions.map(s => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <span className="cache-filter-count">
            显示 {articles.length} 篇
          </span>
        </div>
      )}

      {articles.length === 0 ? (
        <div className="cache-empty">暂无缓存文献，执行搜索后文献将自动入库</div>
      ) : (
        <div className="articles">
          {articles.map((a, i) => {
            const expanded = expandedSet.has(i)
            return (
              <div key={i} className="article-card">
                <div className="article-header">
                  <span
                    className="source-tag"
                    style={{ background: SOURCE_COLORS[a.source] || '#666' }}
                  >
                    {SOURCE_LABELS[a.source] || a.source}
                  </span>
                  <span className="article-date">{a.pub_date || ''}</span>
                </div>
                <a className="article-title" href={a.url} target="_blank" rel="noreferrer">
                  {a.title}
                </a>
                <div className="article-authors">
                  {a.authors.slice(0, 3).join(', ')}
                  {a.authors.length > 3 && ' et al.'}
                </div>
                <div className="article-journal">{a.journal}</div>
                {a.patent_number && (
                  <div className="article-patent">专利号: {a.patent_number}</div>
                )}
                <div className="cache-article-sessions">
                  {a.sessions.map(s => (
                    <span key={s} className="session-tag">{s}</span>
                  ))}
                </div>
                <div className="article-actions">
                  {a.abstract && (
                    <button className="abstract-toggle" onClick={() => toggle(i)}>
                      {expanded ? '收起摘要 ▲' : '查看摘要 ▼'}
                    </button>
                  )}
                  <DownloadButton source={a.source} sourceId={a.source_id} doi={a.doi} pdfFile={a.pdf_file} />
                </div>
                {expanded && a.abstract && (
                  <div className="article-abstract">{a.abstract}</div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
