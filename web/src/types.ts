export interface AuthorDetail {
  name: string
  affiliation_ids: number[]
  orcid: string | null
  email: string | null
}

export interface Article {
  source: string
  source_id: string
  title: string
  authors: string[]
  affiliations?: string[]          // 旧数据没有
  author_details?: AuthorDetail[]
  abstract: string
  journal: string
  topic_score?: number | null      // 贴题程度 0-100
  journal_impact?: number | null   // 期刊影响力得分 0-100
  journal_citedness?: number | null
  journal_h_index?: number | null
  pub_date: string | null
  doi: string | null
  url: string
  keywords: string[]
  patent_number: string | null
}

export interface QueryRecord {
  query: string
  timestamp: string
  new_articles_count: number
}

export interface SourceProgress {
  total: number | null
  fetched: number
  cursor: string | null
  failed: boolean
}

/** 关键词的检索范围 */
export type SearchScope = 'title' | 'title_abstract' | 'mesh' | 'all'

/** 命中较多时优先获取哪些 */
export type SearchSort = 'balanced' | 'date' | 'impact' | 'relevance'

/** 时间以外的筛选条件 */
export type FilterField = 'journal' | 'author' | 'affiliation' | 'type' | 'title' | 'keyword' | 'exclude' | 'free'

export interface SearchFilter {
  field: FilterField
  value: string
}

export interface SearchState {
  sort?: SearchSort
  scope?: SearchScope
  query: string
  sources: Record<string, SourceProgress>
}

export interface QAMessage {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

export interface Session {
  id: string
  name: string
  created_at: string
  queries: QueryRecord[]
  articles: Article[]
  last_search?: SearchState | null
  analysis: string
  qa_history: QAMessage[]
  owner_id: string
  owner_name: string
  visibility: 'private' | 'team' | 'company'
}

export interface SessionSummary {
  id: string
  name: string
  created_at: string
  query_count: number
  article_count: number
  has_analysis: boolean
  owner_name: string
  visibility: 'private' | 'team' | 'company'
}

export interface LogEntry {
  timestamp: string
  level: 'info' | 'success' | 'warning' | 'error'
  message: string
}

export interface CachedArticle extends Article {
  sessions: string[]
  cached_at: string
  pdf_file?: string | null
}

export interface CacheStats {
  total: number
  sessions: string[]
}

export interface UserInfo {
  id: string
  username: string
  display_name: string
  department_id: number | null
  department_name: string | null
  role: 'admin' | 'user'
}

export interface DepartmentInfo {
  id: number
  name: string
}

export interface AppConfig {
  llm: { provider: string; model: string; temperature: number | null; base_url: string }
  search: { max_results: number; date_from: string; date_to: string; sort: SearchSort; scope: SearchScope }
  output: { language: string; analysis_prompt: string }
  auth: { enabled: boolean }
}

export interface SourceInfo {
  id: string
  name: string
  description: string
  enabled: boolean
  has_api_key: boolean
  api_key_env: string | null
  key_required: boolean
}
