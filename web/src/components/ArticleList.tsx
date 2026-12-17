import { useState } from 'react'
import type { Article, SearchState } from '../types'
import { articleKey } from '../articleKey'
import { isIncidental } from '../topicScore'
import DownloadButton from './DownloadButton'
import AuthorInfo from './AuthorInfo'

type FilterField = 'all' | 'title' | 'abstract' | 'authors' | 'affiliation' | 'journal'
type FilterMode = 'contains' | 'not_contains'
type FilterLogic = 'AND' | 'OR'

interface FilterCondition {
  field: FilterField
  mode: FilterMode
  text: string
}

interface Props {
  articles: Article[]
  originalIndices: number[]
  totalCount: number
  incidentalCount: number
  hideIncidental: boolean
  onHideIncidentalChange: (hide: boolean) => void
  filter1: FilterCondition
  filter2: FilterCondition
  filterLogic: FilterLogic
  onFilter1Change: (f: FilterCondition) => void
  onFilter2Change: (f: FilterCondition) => void
  onFilterLogicChange: (logic: FilterLogic) => void
  searching: boolean
  lastSearch?: SearchState | null
  onLoadMore: () => void
  onClear: () => void
  excludedSet: Set<number>
  onToggleExclude: (index: number) => void
  selectMode: boolean
  selectedSet: Set<number>
  onToggleSelectMode: () => void
  onToggleSelect: (index: number) => void
  onSelectAll: (indices: number[]) => void
  onDeselectAll: () => void
}

const SOURCE_LABELS: Record<string, string> = {
  pubmed: 'PubMed',
  biorxiv: 'bioRxiv',
  patentsview: 'Patent',
  uspto_odp: 'USPTO',
  top_journals: '顶级期刊',
}

const SOURCE_COLORS: Record<string, string> = {
  pubmed: '#2196f3',
  biorxiv: '#e91e63',
  patentsview: '#ff9800',
  uspto_odp: '#9c27b0',
}

const FIELD_LABELS: Record<FilterField, string> = {
  all: '全部',
  title: '标题',
  abstract: '摘要',
  authors: '作者',
  affiliation: '单位',
  journal: '期刊',
}

const MODE_LABELS: Record<FilterMode, string> = {
  contains: '包含',
  not_contains: '不包含',
}

function FilterRow({ condition, onChange }: {
  condition: FilterCondition
  onChange: (f: FilterCondition) => void
}) {
  return (
    <div className="filter-row">
      <select
        value={condition.field}
        onChange={e => onChange({ ...condition, field: e.target.value as FilterField })}
      >
        {Object.entries(FIELD_LABELS).map(([k, v]) => (
          <option key={k} value={k}>{v}</option>
        ))}
      </select>
      <select
        className="filter-mode-select"
        value={condition.mode}
        onChange={e => onChange({ ...condition, mode: e.target.value as FilterMode })}
      >
        {Object.entries(MODE_LABELS).map(([k, v]) => (
          <option key={k} value={k}>{v}</option>
        ))}
      </select>
      <input
        value={condition.text}
        onChange={e => onChange({ ...condition, text: e.target.value })}
        placeholder="关键词..."
      />
    </div>
  )
}

export default function ArticleList({
  articles, originalIndices, totalCount,
  incidentalCount, hideIncidental, onHideIncidentalChange,
  filter1, filter2, filterLogic,
  onFilter1Change, onFilter2Change, onFilterLogicChange,
  searching, lastSearch, onLoadMore, onClear,
  excludedSet, onToggleExclude,
  selectMode, selectedSet, onToggleSelectMode, onToggleSelect,
  onSelectAll, onDeselectAll,
}: Props) {
  const [expandedSet, setExpandedSet] = useState<Set<string>>(new Set())

  const toggle = (key: string) => {
    setExpandedSet(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const isFiltering = !!(filter1.text.trim() || filter2.text.trim())
  const excludedCount = excludedSet.size
  const selectedCount = selectedSet.size
  const selectableIndices = originalIndices.filter(i => !excludedSet.has(i))
  const allSelected = selectMode && selectableIndices.length > 0 && selectableIndices.every(i => selectedSet.has(i))

  const progress = Object.entries(lastSearch?.sources ?? {})
  const hasMore = progress.some(([, p]) => p.cursor || p.failed)

  const handleClearFilter = () => {
    onFilter1Change({ field: 'all', mode: 'contains', text: '' })
    onFilter2Change({ field: 'all', mode: 'contains', text: '' })
  }

  return (
    <div className="article-list">
      <div className="article-list-header">
        <h4>
          文献列表 ({isFiltering || hideIncidental ? `${articles.length} / ${totalCount}` : `${totalCount}`} 篇)
          {selectMode && selectedCount > 0 && (
            <span className="selected-count">已选 {selectedCount} 篇</span>
          )}
          {!selectMode && excludedCount > 0 && (
            <span className="excluded-count">已排除 {excludedCount} 篇</span>
          )}
        </h4>
        <div className="article-list-actions">
          {searching && <span className="searching-indicator">检索中...</span>}
          {totalCount > 0 && !searching && (
            <>
              <button
                className={`select-mode-btn${selectMode ? ' active' : ''}`}
                onClick={onToggleSelectMode}
              >
                {selectMode ? '退出选择' : '选择'}
              </button>
              <button className="clear-articles-btn" onClick={onClear} title="清空所有文献">
                清空
              </button>
            </>
          )}
        </div>
      </div>

      {selectMode && articles.length > 0 && (
        <div className="select-bar">
          <label className="select-all-label">
            <input
              type="checkbox"
              checked={allSelected}
              onChange={() => allSelected ? onDeselectAll() : onSelectAll(selectableIndices)}
            />
            全选
          </label>
          {selectedCount > 0 && (
            <button className="deselect-btn" onClick={onDeselectAll}>清除选择</button>
          )}
        </div>
      )}

      <div className="article-filter-compound">
        <FilterRow condition={filter1} onChange={onFilter1Change} />
        <button
          className={`filter-logic-btn ${filterLogic.toLowerCase()}`}
          onClick={() => onFilterLogicChange(filterLogic === 'AND' ? 'OR' : 'AND')}
          title="点击切换 AND / OR"
        >
          {filterLogic}
        </button>
        <FilterRow condition={filter2} onChange={onFilter2Change} />
        {isFiltering && (
          <button className="filter-clear" onClick={handleClearFilter}>清除</button>
        )}
      </div>

      {(incidentalCount > 0 || hideIncidental) && (
        <label
          className="incidental-toggle"
          title="检索词都不在标题中，摘要里也很少出现。只按字面判断，偶尔会误判贴题的文献"
        >
          <input
            type="checkbox"
            checked={hideIncidental}
            onChange={e => onHideIncidentalChange(e.target.checked)}
          />
          隐藏只是顺带提到检索词的 {incidentalCount} 篇
        </label>
      )}

      {progress.length > 0 && (
        <div className="search-progress">
          <span className="search-progress-query" title={lastSearch?.query}>「{lastSearch?.query}」</span>
          {progress.map(([name, p]) => (
            <span key={name} className={p.failed ? 'search-progress-failed' : ''}>
              {SOURCE_LABELS[name] || name}{' '}
              {p.total != null
                ? `共命中 ${p.total.toLocaleString()} 篇，已获取 ${Math.min(p.fetched, p.total).toLocaleString()} 篇`
                : !p.failed && `已获取 ${p.fetched.toLocaleString()} 篇`}
              {p.failed && '（获取失败，可重试）'}
            </span>
          ))}
          {hasMore && (
            <button className="load-more-btn" onClick={onLoadMore} disabled={searching}>
              {searching ? '加载中...' : '加载更多'}
            </button>
          )}
        </div>
      )}

      {articles.length === 0 ? (
        <div className="article-list-empty">
          {isFiltering ? '无匹配文献' : '暂无文献，请执行检索'}
        </div>
      ) : (
        <div className="articles">
          {articles.map((a, i) => {
            const origIdx = originalIndices[i]
            const key = articleKey(a)
            const excluded = excludedSet.has(origIdx)
            const selected = selectedSet.has(origIdx)
            const expanded = expandedSet.has(key)
            const hasAbstract = !!a.abstract
            return (
              <div
                key={key}
                className={`article-card${excluded ? ' excluded' : ''}${selectMode && selected ? ' selected' : ''}`}
              >
                <div className="article-header">
                  <div className="article-header-left">
                    {selectMode && (
                      <input
                        type="checkbox"
                        className="article-checkbox"
                        checked={selected}
                        disabled={excluded}
                        onChange={() => onToggleSelect(origIdx)}
                      />
                    )}
                    <span className="article-index">[{i + 1}]</span>
                    <span
                      className="source-tag"
                      style={{ background: SOURCE_COLORS[a.source] || '#666' }}
                    >
                      {SOURCE_LABELS[a.source] || a.source}
                    </span>
                  </div>
                  <div className="article-header-right">
                    <span className="article-date">{a.pub_date || ''}</span>
                    {!selectMode && (
                      <button
                        className={`article-exclude-btn${excluded ? ' excluded' : ''}`}
                        onClick={() => onToggleExclude(origIdx)}
                        title={excluded ? '恢复此文献' : '排除此文献'}
                      >
                        {excluded ? '恢复' : '排除'}
                      </button>
                    )}
                  </div>
                </div>
                <a className="article-title" href={a.url} target="_blank" rel="noreferrer">
                  {a.title}
                </a>
                <div className="article-authors">
                  {a.authors.slice(0, 3).join(', ')}
                  {a.authors.length > 3 && ' et al.'}
                </div>
                <AuthorInfo article={a} />
                <div className="article-journal">
                  {a.journal}
                  {a.journal_impact != null && (
                    <span
                      className="journal-impact"
                      title={`近两年篇均被引 ${a.journal_citedness}，h 指数 ${a.journal_h_index}（OpenAlex 数据，不是 JCR 影响因子）`}
                    >
                      影响力 {Math.round(a.journal_impact)}
                    </span>
                  )}
                  {a.topic_score != null && (
                    <span
                      className={`topic-score${isIncidental(a) ? ' low' : ''}`}
                      title="按检索词出现在标题、关键词、摘要中的位置和次数计算（0-100）"
                    >
                      {isIncidental(a) ? '顺带提及' : '贴题'} {a.topic_score}
                    </span>
                  )}
                </div>
                {a.patent_number && (
                  <div className="article-patent">专利号: {a.patent_number}</div>
                )}
                <div className="article-actions">
                  {hasAbstract && (
                    <button
                      className="abstract-toggle"
                      onClick={() => toggle(key)}
                    >
                      {expanded ? '收起摘要 ▲' : '查看摘要 ▼'}
                    </button>
                  )}
                  <DownloadButton source={a.source} sourceId={a.source_id} doi={a.doi} />
                </div>
                {expanded && hasAbstract && (
                  <div className="article-abstract">{a.abstract}</div>
                )}
              </div>
            )
          })}
          {hasMore && (
            <button className="load-more-btn load-more-bottom" onClick={onLoadMore} disabled={searching}>
              {searching ? '加载中...' : '加载更多'}
            </button>
          )}
        </div>
      )}
    </div>
  )
}
