import type { SearchFilter, SearchScope, SearchSort, Session, SessionSummary, LogEntry, QAMessage, Article, CachedArticle, CacheStats, SourceInfo, AppConfig, UserInfo, DepartmentInfo } from './types'

const BASE = '/api'

// --- JWT Token 管理 ---

const TOKEN_KEY = 'bioscholars_token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

export function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

// --- 通用请求函数 ---

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: authHeaders(),
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return res.json()
}

// --- 认证 API ---

interface TokenResponse {
  access_token: string
  token_type: string
  user: UserInfo
}

export async function login(username: string, password: string): Promise<TokenResponse> {
  return request('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
}

export async function register(
  username: string,
  password: string,
  displayName: string,
  departmentId?: number | null,
): Promise<TokenResponse> {
  return request('/auth/register', {
    method: 'POST',
    body: JSON.stringify({
      username,
      password,
      display_name: displayName,
      department_id: departmentId ?? null,
    }),
  })
}

export async function getMe(): Promise<UserInfo> {
  return request('/auth/me')
}

export async function listDepartments(): Promise<DepartmentInfo[]> {
  return request('/auth/departments')
}

export async function createDepartment(name: string): Promise<DepartmentInfo> {
  return request('/auth/departments', {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
}

export async function deleteDepartment(id: number): Promise<void> {
  await request(`/auth/departments/${id}`, { method: 'DELETE' })
}

export async function listUsers(): Promise<UserInfo[]> {
  return request('/auth/users')
}

export async function changePassword(oldPassword: string, newPassword: string): Promise<void> {
  await request('/auth/me/password', {
    method: 'PUT',
    body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
  })
}

export async function adminResetPassword(userId: string, newPassword: string): Promise<void> {
  await request(`/auth/users/${userId}/password`, {
    method: 'PUT',
    body: JSON.stringify({ new_password: newPassword }),
  })
}

export async function updateUserRole(userId: string, role: string): Promise<UserInfo> {
  const res = await request<{ ok: boolean; user: UserInfo }>(`/auth/users/${userId}/role`, {
    method: 'PUT',
    body: JSON.stringify({ role }),
  })
  return res.user
}

// --- 会话 API ---

export async function listSessions(): Promise<SessionSummary[]> {
  return request('/sessions')
}

export async function createSession(name: string): Promise<{ id: string; name: string }> {
  return request('/sessions', {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
}

export async function getSession(id: string): Promise<Session> {
  return request(`/sessions/${id}`)
}

export async function deleteSession(id: string): Promise<void> {
  await request(`/sessions/${id}`, { method: 'DELETE' })
}

export async function clearArticles(id: string): Promise<void> {
  await request(`/sessions/${id}/articles`, { method: 'DELETE' })
}

export async function renameSession(id: string, name: string): Promise<void> {
  await request(`/sessions/${id}/name`, {
    method: 'PATCH',
    body: JSON.stringify({ name }),
  })
}

export async function updateVisibility(id: string, visibility: string): Promise<void> {
  await request(`/sessions/${id}/visibility`, {
    method: 'PATCH',
    body: JSON.stringify({ visibility }),
  })
}

// --- SSE 流式 API ---

/**
 * 解析 SSE 流，调用 onLog 回调推送日志，返回最终的 complete 事件数据
 */
async function readSSEStream<T>(
  response: Response,
  onLog: (log: LogEntry) => void,
  signal?: AbortSignal,
  onEvent?: (data: Record<string, unknown>) => void,
): Promise<T | null> {
  const reader = response.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result: T | null = null

  // 监听 abort 信号，取消读取
  if (signal) {
    signal.addEventListener('abort', () => reader.cancel(), { once: true })
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })

      const parts = buffer.split('\n\n')
      buffer = parts.pop()!

      for (const part of parts) {
        const trimmed = part.trim()
        if (!trimmed) continue

        for (const line of trimmed.split('\n')) {
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6))
              if (data.type === 'log') {
                onLog({
                  timestamp: data.timestamp,
                  level: data.level,
                  message: data.message,
                })
              } else if (data.type === 'complete') {
                result = data as T
              } else if (data.type === 'error') {
                throw new Error(data.message)
              } else if (onEvent) {
                onEvent(data)
              }
            } catch (e) {
              if (e instanceof SyntaxError) continue
              throw e
            }
          }
        }
      }
    }
  } catch (e) {
    // 被 abort 时 reader.read() 会抛出异常，静默处理
    if (signal?.aborted) return null
    throw e
  }

  if (!result) throw new Error('未收到完成事件')
  return result
}

export async function listSources(): Promise<SourceInfo[]> {
  return request('/sources')
}

export async function searchWithLogs(
  sessionId: string,
  query: string,
  onLog: (log: LogEntry) => void,
  maxResults = 200,
  signal?: AbortSignal,
  sources?: string[],
  onArticles?: (articles: Article[]) => void,
  dateFrom?: string,
  dateTo?: string,
  useAi = false,
  loadMore = false,
  sort?: SearchSort,
  filters?: SearchFilter[],
  scope?: SearchScope,
): Promise<{ new_count: number; total_count: number; query: string } | null> {
  const body: Record<string, unknown> = { query, max_results: maxResults }
  if (sources) body.sources = sources
  // 空串表示不限时间，也要传给后端
  if (dateFrom !== undefined) body.date_from = dateFrom
  if (dateTo !== undefined) body.date_to = dateTo
  if (filters?.length) body.filters = filters
  if (useAi) body.use_ai = true
  if (sort) body.sort = sort
  if (scope) body.scope = scope
  if (loadMore) body.load_more = true
  const res = await fetch(`${BASE}/sessions/${sessionId}/search`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return readSSEStream(res, onLog, signal, (data) => {
    if (data.type === 'articles' && onArticles) {
      onArticles(data.articles as Article[])
    }
  })
}

export async function analyzeWithLogs(
  sessionId: string,
  onLog: (log: LogEntry) => void,
  signal?: AbortSignal,
  articleIndices?: number[] | null,
  focus?: string,
): Promise<{ analysis: string; article_count: number } | null> {
  const body: Record<string, unknown> = {}
  if (articleIndices != null) {
    body.article_indices = articleIndices
  }
  if (focus) {
    body.focus = focus
  }
  const res = await fetch(`${BASE}/sessions/${sessionId}/analyze`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return readSSEStream(res, onLog, signal)
}

export async function fetchDetailsWithLogs(
  sessionId: string,
  articleIndices: number[],
  onLog: (log: LogEntry) => void,
  signal?: AbortSignal,
): Promise<{ updated_count: number } | null> {
  const res = await fetch(`${BASE}/sessions/${sessionId}/fetch-details`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ article_indices: articleIndices }),
    signal,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return readSSEStream(res, onLog, signal)
}

// --- 文献问答 API ---

export async function qaWithLogs(
  sessionId: string,
  question: string,
  history: Pick<QAMessage, 'role' | 'content'>[],
  onLog: (log: LogEntry) => void,
  signal?: AbortSignal,
): Promise<{ answer: string } | null> {
  const res = await fetch(`${BASE}/sessions/${sessionId}/qa`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ question, history }),
    signal,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return readSSEStream(res, onLog, signal)
}

// --- 全网搜索 PDF 全文 API ---

export interface PdfSearchResult {
  found: boolean
  pdf_url?: string
  found_via?: string
  filename?: string
  download_failed?: boolean
  error?: string
}

export async function searchPdfWithLogs(
  source: string,
  sourceId: string,
  doi: string,
  onLog: (log: LogEntry) => void,
  signal?: AbortSignal,
): Promise<PdfSearchResult | null> {
  const params = new URLSearchParams({ doi })
  const headers = authHeaders()
  delete headers['Content-Type']  // GET 请求不需要
  const res = await fetch(
    `${BASE}/search-pdf/${source}/${sourceId}?${params.toString()}`,
    { signal, headers },
  )
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return readSSEStream<PdfSearchResult>(res, onLog, signal)
}

// --- 配置 API ---

export async function getConfig(): Promise<AppConfig> {
  return request('/config')
}

export async function updateConfig(data: Partial<AppConfig>): Promise<AppConfig> {
  return request('/config', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

// --- 本地文献缓存 API ---

export async function getCacheStats(): Promise<CacheStats> {
  return request('/cache')
}

export async function getCacheArticles(session?: string): Promise<CachedArticle[]> {
  const params = session ? `?session=${encodeURIComponent(session)}` : ''
  return request(`/cache/articles${params}`)
}

export async function clearCache(): Promise<{ removed: number }> {
  return request('/cache', { method: 'DELETE' })
}

// --- 系统设置 API ---

export interface StorageSettings {
  data_dir: string
  resolved_path: string
}

export async function getStorageSettings(): Promise<StorageSettings> {
  return request('/system/storage')
}

export interface UpdateStorageResult extends StorageSettings {
  ok: boolean
  migrated: boolean
  migrated_items?: string[]
}

export async function updateStorageSettings(dataDir: string): Promise<UpdateStorageResult> {
  return request('/system/storage', {
    method: 'PUT',
    body: JSON.stringify({ data_dir: dataDir }),
  })
}
