import { useState, useEffect, useCallback, useRef, useMemo } from 'react'
import type { Session, SessionSummary, LogEntry, QAMessage, Article, SourceInfo, AppConfig, SearchScope, SearchSort } from './types'
import * as api from './api'
import { articleKey } from './articleKey'
import { isIncidental } from './topicScore'
import { useResizablePanels } from './hooks/useResizablePanels'
import { useAuth } from './contexts/AuthContext'
import LoginPage from './components/LoginPage'
import SessionList from './components/SessionList'
import SearchBar from './components/SearchBar'
import FilterBuilder from './components/FilterBuilder'
import type { FilterRow } from './components/FilterBuilder'
import QueryHistory from './components/QueryHistory'
import ArticleList from './components/ArticleList'
import AnalysisReport from './components/AnalysisReport'
import ActivityLog from './components/ActivityLog'
import QAPanel from './components/QAPanel'
import InstitutionAuthors from './components/InstitutionAuthors'
import SettingsPanel from './components/SettingsPanel'
import LLMStatusBar from '../../tools/llm_monitor/frontend/LLMStatusBar.tsx'
import './App.css'

export default function App() {
  const { user, authEnabled, loading: authLoading, logout } = useAuth()

  // 认证加载中
  if (authLoading) {
    return <div className="app-loading">加载中...</div>
  }

  // 需要认证但未登录
  if (authEnabled && !user) {
    return <LoginPage />
  }

  return <MainApp user={user} authEnabled={authEnabled} onLogout={logout} />
}

function MainApp({ user, authEnabled, onLogout }: {
  user: ReturnType<typeof useAuth>['user']
  authEnabled: boolean
  onLogout: () => void
}) {
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [session, setSession] = useState<Session | null>(null)
  const [searching, setSearching] = useState(false)
  const [analyzing, setAnalyzing] = useState(false)
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [allSources, setAllSources] = useState<SourceInfo[]>([])
  const [enabledSources, setEnabledSources] = useState<Set<string>>(new Set())
  const [appConfig, setAppConfig] = useState<AppConfig | null>(null)
  const [maxResults, setMaxResults] = useState(200)
  const [hideIncidental, setHideIncidental] = useState(false)
  const [searchScope, setSearchScope] = useState<SearchScope>('title_abstract')
  const [searchSort, setSearchSort] = useState<SearchSort>('balanced')
  const [searchFilters, setSearchFilters] = useState<FilterRow[]>([])
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [qaMessages, setQaMessages] = useState<QAMessage[]>([])
  const [qaLoading, setQaLoading] = useState(false)
  type MiddleTab = 'analysis' | 'qa' | 'institution'
  const [middleTab, setMiddleTab] = useState<MiddleTab>('analysis')
  const [institutionQuery, setInstitutionQuery] = useState('')
  const { panelSizes, containerRef, handleMouseDown } = useResizablePanels([0.4, 0.4, 0.2])
  const abortRef = useRef<AbortController | null>(null)

  // 文献筛选（双条件）
  type FilterField = 'all' | 'title' | 'abstract' | 'authors' | 'affiliation' | 'journal'
  type FilterMode = 'contains' | 'not_contains'
  type FilterLogic = 'AND' | 'OR'
  const [filter1Field, setFilter1Field] = useState<FilterField>('all')
  const [filter1Mode, setFilter1Mode] = useState<FilterMode>('contains')
  const [filter1Text, setFilter1Text] = useState('')
  const [filter2Field, setFilter2Field] = useState<FilterField>('all')
  const [filter2Mode, setFilter2Mode] = useState<FilterMode>('contains')
  const [filter2Text, setFilter2Text] = useState('')
  const [filterLogic, setFilterLogic] = useState<FilterLogic>('AND')
  const [excludedSet, setExcludedSet] = useState<Set<number>>(new Set())
  const [selectMode, setSelectMode] = useState(false)
  const [selectedSet, setSelectedSet] = useState<Set<number>>(new Set())

  const toggleExclude = useCallback((index: number) => {
    setExcludedSet(prev => {
      const next = new Set(prev)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
  }, [])

  const toggleSelect = useCallback((index: number) => {
    setSelectedSet(prev => {
      const next = new Set(prev)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
  }, [])

  const handleToggleSelectMode = useCallback(() => {
    setSelectMode(prev => {
      if (prev) setSelectedSet(new Set())  // 退出选择模式时清除选中
      return !prev
    })
  }, [])

  // 单条件匹配函数
  const matchCondition = useCallback((a: Article, field: FilterField, mode: FilterMode, kw: string): boolean => {
    if (!kw) return true  // 空关键词视为无条件
    let found: boolean
    if (field === 'all') {
      found = [a.title, a.abstract, a.authors.join(' '), a.journal, ...(a.affiliations ?? [])]
        .some(f => f?.toLowerCase().includes(kw))
    } else if (field === 'authors') {
      found = a.authors.join(' ').toLowerCase().includes(kw)
    } else if (field === 'affiliation') {
      found = (a.affiliations ?? []).some(x => x.toLowerCase().includes(kw))
    } else {
      found = (a[field] ?? '').toLowerCase().includes(kw)
    }
    return mode === 'contains' ? found : !found
  }, [])

  const { filteredArticles, filteredIndices, filteredOriginalIndices } = useMemo(() => {
    const articles = session?.articles ?? []
    const kw1 = filter1Text.trim().toLowerCase()
    const kw2 = filter2Text.trim().toLowerCase()
    const hasFilter = !!(kw1 || kw2) || hideIncidental

    if (!hasFilter) {
      const allIndices = articles.map((_, i) => i)
      let indices: number[] | null = null
      if (selectMode && selectedSet.size > 0) {
        indices = allIndices.filter(i => selectedSet.has(i))
      } else if (excludedSet.size > 0) {
        indices = allIndices.filter(i => !excludedSet.has(i))
      }
      return { filteredArticles: articles, filteredIndices: indices, filteredOriginalIndices: allIndices }
    }

    const results: Article[] = []
    const indices: number[] = []
    const origIndices: number[] = []
    articles.forEach((a, i) => {
      const m1 = matchCondition(a, filter1Field, filter1Mode, kw1)
      const m2 = matchCondition(a, filter2Field, filter2Mode, kw2)
      const match = filterLogic === 'AND' ? (m1 && m2) : (m1 || m2)
      if (match && !(hideIncidental && isIncidental(a))) {
        results.push(a)
        origIndices.push(i)
        if (selectMode && selectedSet.size > 0) {
          if (selectedSet.has(i)) indices.push(i)
        } else if (!excludedSet.has(i)) {
          indices.push(i)
        }
      }
    })
    return { filteredArticles: results, filteredIndices: indices, filteredOriginalIndices: origIndices }
  }, [session, filter1Field, filter1Mode, filter1Text, filter2Field, filter2Mode, filter2Text, filterLogic, hideIncidental, excludedSet, selectMode, selectedSet, matchCondition])

  // 更新当前会话的文献：列表会重新排序，排除与勾选按文献对应到新位置
  const sessionRef = useRef<Session | null>(null)
  useEffect(() => { sessionRef.current = session }, [session])
  const replaceSession = useCallback((next: Session) => {
    const prev = sessionRef.current
    if (!prev || prev.id !== next.id) return  // 已切换到其他会话
    const position = new Map(next.articles.map((a, i) => [articleKey(a), i]))
    const remap = (indices: Set<number>) => {
      const result = new Set<number>()
      indices.forEach(i => {
        const article = prev.articles[i]
        const pos = article && position.get(articleKey(article))
        if (pos !== undefined) result.add(pos)
      })
      return result
    }
    setExcludedSet(remap)
    setSelectedSet(remap)
    sessionRef.current = next
    setSession(next)
  }, [])

  // 机构作者统计的范围：当前会话的全部文献（不受筛选影响），不含已排除的
  const includedArticles = useMemo(
    () => (session?.articles ?? []).filter((_, i) => !excludedSet.has(i)),
    [session, excludedSet],
  )

  const loadSessions = useCallback(async () => {
    const list = await api.listSessions()
    setSessions(list)
  }, [])

  const loadSession = useCallback(async (id: string) => {
    const s = await api.getSession(id)
    setSession(s)
    setActiveId(id)
    setFilter1Text(''); setFilter1Field('all'); setFilter1Mode('contains')
    setFilter2Text(''); setFilter2Field('all'); setFilter2Mode('contains')
    setFilterLogic('AND')
    setExcludedSet(new Set())
    setSelectMode(false)
    setSelectedSet(new Set())
    setQaMessages(s.qa_history || [])
    setQaLoading(false)
  }, [])

  useEffect(() => {
    loadSessions()
    api.listSources().then(sources => {
      setAllSources(sources)
      setEnabledSources(new Set(sources.filter(s => s.enabled).map(s => s.id)))
    })
    api.getConfig().then(cfg => {
      setAppConfig(cfg)
      setMaxResults(cfg.search.max_results)
      setSearchSort(cfg.search.sort)
      setSearchScope(cfg.search.scope)
      // 缺省日期：起始 5 年前，截止今天
      const today = new Date().toISOString().slice(0, 10)
      if (cfg.search.date_from) {
        setDateFrom(cfg.search.date_from)
      } else {
        const d = new Date()
        d.setFullYear(d.getFullYear() - 5)
        setDateFrom(d.toISOString().slice(0, 10))
      }
      setDateTo(cfg.search.date_to || today)
    })
  }, [loadSessions])

  const handleNew = useCallback(async () => {
    setFilter1Text(''); setFilter2Text('')
    setLogs([])
    setQaMessages([])
    setQaLoading(false)
    try {
      const { id } = await api.createSession('未命名会话')
      await loadSessions()
      await loadSession(id)
    } catch (e) {
      alert(`创建会话失败: ${e instanceof Error ? e.message : '未知错误'}`)
    }
  }, [loadSessions, loadSession])

  const createSessionForQuery = async (query: string): Promise<string> => {
    // 用查询词生成 session 名称（截断过长的查询）
    const name = query.length > 30 ? query.slice(0, 30) + '...' : query
    const { id } = await api.createSession(name)
    await loadSessions()
    await loadSession(id)
    return id
  }

  const handleDelete = async (id: string) => {
    try {
      await api.deleteSession(id)
      if (activeId === id) {
        setActiveId(null)
        setSession(null)
      }
      await loadSessions()
    } catch (e) {
      alert(`删除失败: ${e instanceof Error ? e.message : '未知错误'}`)
    }
  }

  const handleRename = async (id: string, name: string) => {
    try {
      await api.renameSession(id, name)
      await loadSessions()
      if (activeId === id) await loadSession(id)
    } catch (e) {
      alert(`重命名失败: ${e instanceof Error ? e.message : '未知错误'}`)
    }
  }

  const handleClearArticles = async () => {
    if (!activeId) return
    await api.clearArticles(activeId)
    await loadSession(activeId)
    await loadSessions()
  }

  const addLog = useCallback((log: LogEntry) => {
    setLogs(prev => [...prev, log])
  }, [])

  const handleToggleSource = useCallback((id: string) => {
    setEnabledSources(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const handleStop = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
  }, [])

  const handleConfigSave = useCallback(async (data: Partial<AppConfig>) => {
    const updated = await api.updateConfig(data)
    setAppConfig(updated)
  }, [])

  const handleVisibilityChange = async (id: string, visibility: string) => {
    await api.updateVisibility(id, visibility)
    await loadSessions()
    // 如果是当前活跃会话，也刷新详情
    if (activeId === id) {
      await loadSession(id)
    }
  }

  const handleSearch = async (query: string, useAi: boolean) => {
    // 有活跃 session 时追加搜索，否则创建新 session
    let sid = activeId
    if (!sid) {
      sid = await createSessionForQuery(query)
    } else if (session?.name === '未命名会话') {
      // 首次搜索时用查询词重命名
      const name = query.length > 30 ? query.slice(0, 30) + '...' : query
      await api.renameSession(sid, name)
      await loadSessions()
    }
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setSearching(true)
    setLogs([])
    try {
      await api.searchWithLogs(
        sid, query, addLog, maxResults, ctrl.signal,
        Array.from(enabledSources),
        (articles) => {
          // 每个数据源完成后立即更新文献列表
          const current = sessionRef.current
          if (current && current.id === sid) replaceSession({ ...current, articles })
        },
        dateFrom,
        dateTo,
        useAi,
        false,
        searchSort,
        searchFilters
          .filter(f => f.value.trim())
          .map(({ field, value }) => ({ field, value: value.trim() })),
        searchScope,
      )
      // 最终刷新完整 session 数据（含 queries 等）
      await loadSession(sid)
      await loadSessions()
    } catch (e) {
      if (ctrl.signal.aborted) {
        addLog({ timestamp: new Date().toISOString(), level: 'warning', message: '检索已停止' })
        // 停止后也刷新一次，拿到已入库的文献
        await loadSession(sid)
      } else {
        throw e
      }
    } finally {
      abortRef.current = null
      setSearching(false)
    }
  }

  // 继续获取最近一次检索的后续结果，保留当前的筛选、排除与勾选
  const handleLoadMore = async () => {
    const sid = activeId
    if (!sid || searching) return
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setSearching(true)
    setLogs([])
    try {
      await api.searchWithLogs(
        sid, '', addLog, maxResults, ctrl.signal, undefined,
        (articles) => {
          const current = sessionRef.current
          if (current && current.id === sid) replaceSession({ ...current, articles })
        },
        undefined, undefined, false, true,
      )
    } catch (e) {
      addLog({
        timestamp: new Date().toISOString(),
        level: ctrl.signal.aborted ? 'warning' : 'error',
        message: ctrl.signal.aborted ? '加载已停止' : `加载失败: ${e instanceof Error ? e.message : '未知错误'}`,
      })
    } finally {
      abortRef.current = null
      setSearching(false)
      replaceSession(await api.getSession(sid))
      await loadSessions()
    }
  }

  const handleAnalyze = async (focus: string) => {
    if (!activeId) return
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setAnalyzing(true)
    setLogs([])
    try {
      await api.analyzeWithLogs(activeId, addLog, ctrl.signal, filteredIndices, focus)
      await loadSession(activeId)
    } catch (e) {
      if (ctrl.signal.aborted) {
        addLog({ timestamp: new Date().toISOString(), level: 'warning', message: '综述生成已停止' })
      } else {
        throw e
      }
    } finally {
      abortRef.current = null
      setAnalyzing(false)
    }
  }

  const handleQA = async (question: string) => {
    if (!activeId) return
    const userMsg: QAMessage = {
      role: 'user',
      content: question,
      timestamp: new Date().toISOString(),
    }
    setQaMessages(prev => [...prev, userMsg])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setQaLoading(true)
    setLogs([])
    try {
      const history = qaMessages.map(m => ({ role: m.role, content: m.content }))
      const result = await api.qaWithLogs(activeId, question, history, addLog, ctrl.signal)
      if (result) {
        const assistantMsg: QAMessage = {
          role: 'assistant',
          content: result.answer,
          timestamp: new Date().toISOString(),
        }
        setQaMessages(prev => [...prev, assistantMsg])
      }
    } catch (e) {
      if (ctrl.signal.aborted) {
        addLog({ timestamp: new Date().toISOString(), level: 'warning', message: '问答已停止' })
      } else {
        throw e
      }
    } finally {
      abortRef.current = null
      setQaLoading(false)
    }
  }

  return (
    <div className="app">
      <LLMStatusBar getHeaders={api.authHeaders} />
      <header className="app-header">
        <h1>BioScholar</h1>
        <span className="app-subtitle">生物医药文献智能检索与分析</span>
        <div className="header-right">
          {authEnabled && user && (
            <div className="user-info">
              <span className="user-name">{user.display_name}</span>
              {user.role === 'admin' && <span className="user-role-tag">管理员</span>}
              <button className="logout-btn" onClick={onLogout}>退出</button>
            </div>
          )}
          <button className="settings-gear-btn" onClick={() => setSettingsOpen(true)} title="设置">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="currentColor">
              <path d="M11.078 0l.856 3.014c.576.2 1.12.468 1.617.796l3.03-.794 1.078 1.868-2.17 2.222c.12.594.17 1.2.15 1.8l2.225 2.166-1.078 1.868-3.053-.74a7.04 7.04 0 01-1.617.796L11.078 17H8.922l-.856-3.014a7.04 7.04 0 01-1.617-.796l-3.053.74-1.078-1.868 2.225-2.166a7.1 7.1 0 01.15-1.8L2.523 5.884 3.6 4.016l3.03.794a7.04 7.04 0 011.617-.796L9.103 1h1.975zM10 6.5a2 2 0 100 4 2 2 0 000-4z"/>
            </svg>
          </button>
        </div>
      </header>
      <div className="app-body">
        <aside className="sidebar">
          <div className="sidebar-search">
            <SearchBar
              onSearch={handleSearch}
              onStop={handleStop}
              loading={searching}
              scope={searchScope}
              onScopeChange={setSearchScope}
              sort={searchSort}
              onSortChange={setSearchSort}
            />
            <FilterBuilder
              filters={searchFilters}
              onChange={setSearchFilters}
              dateFrom={dateFrom}
              dateTo={dateTo}
              onDateChange={(from, to) => { setDateFrom(from); setDateTo(to) }}
              disabled={searching}
            />
            {session && <QueryHistory queries={session.queries} />}
          </div>
          <SessionList
            sessions={sessions}
            activeId={activeId}
            onSelect={loadSession}
            onNew={handleNew}
            onDelete={handleDelete}
            onRename={handleRename}
            authEnabled={authEnabled}
            onVisibilityChange={handleVisibilityChange}
            userDepartmentId={user?.department_id}
          />
        </aside>
        <main className="main-content">
          {session ? (
            <div className="resizable-panels" ref={containerRef}>
              <div className="panel panel-articles" style={{ height: panelSizes.topHeight }}>
                <ArticleList
                  articles={filteredArticles}
                  originalIndices={filteredOriginalIndices}
                  totalCount={session.articles.length}
                  incidentalCount={session.articles.filter(isIncidental).length}
                  hideIncidental={hideIncidental}
                  onHideIncidentalChange={setHideIncidental}
                  filter1={{ field: filter1Field, mode: filter1Mode, text: filter1Text }}
                  filter2={{ field: filter2Field, mode: filter2Mode, text: filter2Text }}
                  filterLogic={filterLogic}
                  onFilter1Change={(f) => { setFilter1Field(f.field); setFilter1Mode(f.mode); setFilter1Text(f.text) }}
                  onFilter2Change={(f) => { setFilter2Field(f.field); setFilter2Mode(f.mode); setFilter2Text(f.text) }}
                  onFilterLogicChange={setFilterLogic}
                  searching={searching}
                  lastSearch={session.last_search}
                  onLoadMore={handleLoadMore}
                  onClear={handleClearArticles}
                  excludedSet={excludedSet}
                  onToggleExclude={toggleExclude}
                  selectMode={selectMode}
                  selectedSet={selectedSet}
                  onToggleSelectMode={handleToggleSelectMode}
                  onToggleSelect={toggleSelect}
                  onSelectAll={(indices) => setSelectedSet(new Set(indices))}
                  onDeselectAll={() => setSelectedSet(new Set())}
                />
              </div>
              <div className="resize-handle" onMouseDown={e => handleMouseDown(0, e)} />
              <div className="panel panel-analysis" style={{ height: panelSizes.middleHeight }}>
                <div className="analysis-tabs">
                  <button
                    className={`analysis-tab ${middleTab === 'analysis' ? 'active' : ''}`}
                    onClick={() => setMiddleTab('analysis')}
                  >
                    综述报告
                  </button>
                  <button
                    className={`analysis-tab ${middleTab === 'qa' ? 'active' : ''}`}
                    onClick={() => setMiddleTab('qa')}
                  >
                    文献问答
                  </button>
                  <button
                    className={`analysis-tab ${middleTab === 'institution' ? 'active' : ''}`}
                    onClick={() => setMiddleTab('institution')}
                  >
                    机构作者
                  </button>
                </div>
                {middleTab === 'institution' ? (
                  <InstitutionAuthors
                    articles={includedArticles}
                    query={institutionQuery}
                    onQueryChange={setInstitutionQuery}
                  />
                ) : middleTab === 'analysis' ? (
                  <AnalysisReport
                    analysis={session.analysis}
                    articleCount={filteredIndices?.length ?? filteredArticles.length}
                    onAnalyze={handleAnalyze}
                    onStop={handleStop}
                    loading={analyzing}
                    sessionName={session.name}
                  />
                ) : (
                  <QAPanel
                    messages={qaMessages}
                    onSend={handleQA}
                    onStop={handleStop}
                    loading={qaLoading}
                    articleCount={filteredArticles.length}
                  />
                )}
              </div>
              <div className="resize-handle" onMouseDown={e => handleMouseDown(1, e)} />
              <div className="panel panel-console">
                <ActivityLog logs={logs} onClear={() => setLogs([])} />
              </div>
            </div>
          ) : (
            <>
              <div className="no-session">
                <p>在左上方输入关键词开始检索</p>
              </div>
              <div className="panel-console-standalone">
                <ActivityLog logs={logs} onClear={() => setLogs([])} />
              </div>
            </>
          )}
        </main>
      </div>
      <SettingsPanel
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        sources={allSources}
        enabledSources={enabledSources}
        onToggle={handleToggleSource}
        config={appConfig}
        onConfigSave={handleConfigSave}
        maxResults={maxResults}
        onMaxResultsChange={setMaxResults}
        dateFrom={dateFrom}
        dateTo={dateTo}
        onDateFromChange={setDateFrom}
        onDateToChange={setDateTo}
        authEnabled={authEnabled}
        user={user}
      />
    </div>
  )
}
