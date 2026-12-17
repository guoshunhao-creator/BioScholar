import type { QueryRecord } from '../types'

interface Props {
  queries: QueryRecord[]
}

export default function QueryHistory({ queries }: Props) {
  if (queries.length === 0) return null
  return (
    <div className="query-history">
      <h4>查询历史</h4>
      <ol>
        {queries.map((q, i) => (
          <li key={i}>
            <span className="query-text">{q.query}</span>
            <span className="query-meta"> (+{q.new_articles_count} 篇新增)</span>
          </li>
        ))}
      </ol>
    </div>
  )
}
