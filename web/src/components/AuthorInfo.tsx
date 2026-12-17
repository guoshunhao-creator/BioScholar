import { useState } from 'react'
import type { Article } from '../types'

/** 作者单位：默认显示第一个单位，展开后列出全部作者及其单位、ORCID、邮箱 */
export default function AuthorInfo({ article }: { article: Article }) {
  const [expanded, setExpanded] = useState(false)
  const affiliations = article.affiliations ?? []
  const details = article.author_details ?? []
  const hasContact = details.some(d => d.orcid || d.email)

  if (affiliations.length === 0 && !hasContact) return null

  return (
    <div className="author-info">
      <div className="author-info-summary">
        {affiliations.length > 0 && (
          <span className="author-info-first" title={affiliations[0]}>{affiliations[0]}</span>
        )}
        <button className="abstract-toggle" onClick={() => setExpanded(v => !v)}>
          {expanded
            ? '收起 ▲'
            : affiliations.length > 1 ? `全部作者与单位（${affiliations.length} 个单位）▼` : '作者详情 ▼'}
        </button>
      </div>
      {expanded && (
        <div className="author-info-detail">
          <div>
            {details.map((d, i) => (
              <span key={i} className="author-info-name">
                {d.name}
                {d.affiliation_ids.length > 0 && (
                  <sup>{d.affiliation_ids.map(n => n + 1).join(',')}</sup>
                )}
                {d.orcid && (
                  <a href={`https://orcid.org/${d.orcid}`} target="_blank" rel="noreferrer">ORCID</a>
                )}
                {d.email && <a href={`mailto:${d.email}`}>{d.email}</a>}
              </span>
            ))}
          </div>
          {affiliations.length > 0 && (
            <ol>
              {affiliations.map((name, i) => <li key={i}>{name}</li>)}
            </ol>
          )}
        </div>
      )}
    </div>
  )
}
