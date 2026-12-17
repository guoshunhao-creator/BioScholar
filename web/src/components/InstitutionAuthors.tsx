import { useMemo, useState } from 'react'
import type { Article } from '../types'
import { articleKey } from '../articleKey'
import { findInstitutionAuthors, topInstitutions } from '../institutionAuthors'

interface Props {
  articles: Article[]
  query: string
  onQueryChange: (query: string) => void
}

/** 列出当前文献中来自指定学校 / 机构的作者，论文默认折叠 */
export default function InstitutionAuthors({ articles, query, onQueryChange }: Props) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set())

  const authors = useMemo(() => findInstitutionAuthors(articles, query), [articles, query])
  const suggestions = useMemo(() => topInstitutions(articles, 15), [articles])
  const paperCount = useMemo(
    () => new Set(authors.flatMap(a => a.papers.map(p => articleKey(p.article)))).size,
    [authors],
  )
  const missing = useMemo(() => articles.filter(a => !a.author_details?.length).length, [articles])
  const allExpanded = authors.length > 0 && authors.every(a => expanded.has(a.id))

  const toggle = (id: string) => {
    setExpanded(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <div className="inst-panel">
      <div className="inst-search">
        <input
          value={query}
          onChange={e => onQueryChange(e.target.value)}
          placeholder="输入机构英文名，多种写法用分号隔开（如: Peking University; PKU）"
        />
        {query && <button className="filter-clear" onClick={() => onQueryChange('')}>清除</button>}
      </div>

      {missing > 0 && (
        <p className="inst-hint">有 {missing} 篇文献没有作者单位信息，用原检索词重新检索可补上</p>
      )}

      {!query.trim() ? (
        suggestions.length > 0 ? (
          <>
            <p className="inst-hint">当前文献中出现较多的机构，点击查看其作者：</p>
            <div className="inst-suggestions">
              {suggestions.map(s => (
                <button key={s.name} onClick={() => onQueryChange(s.name)}>
                  {s.name}（{s.count} 篇）
                </button>
              ))}
            </div>
          </>
        ) : (
          <p className="inst-hint">暂无带作者单位的文献，请先检索</p>
        )
      ) : authors.length === 0 ? (
        <p className="inst-hint">没有找到来自该机构的作者。请使用英文名称，或换一种写法再试</p>
      ) : (
        <>
          <div className="inst-summary">
            <span>共 {authors.length} 位作者，涉及 {paperCount} 篇文献</span>
            <button
              className="abstract-toggle"
              onClick={() => setExpanded(allExpanded ? new Set() : new Set(authors.map(a => a.id)))}
            >
              {allExpanded ? '全部收起' : '全部展开'}
            </button>
          </div>
          <ul className="inst-authors">
            {authors.map(author => {
              const open = expanded.has(author.id)
              return (
                <li key={author.id}>
                  <div className="inst-author-row">
                    <button className="inst-author-name" onClick={() => toggle(author.id)} aria-expanded={open}>
                      {open ? '▼' : '▶'} {author.name}
                      <span className="inst-count">{author.papers.length} 篇</span>
                    </button>
                    {author.orcid && (
                      <a href={`https://orcid.org/${author.orcid}`} target="_blank" rel="noreferrer">ORCID</a>
                    )}
                    {author.emails.map(email => (
                      <a key={email} href={`mailto:${email}`}>{email}</a>
                    ))}
                  </div>
                  <div className="inst-affiliation" title={author.affiliations.join('\n')}>
                    {author.affiliations[0]}
                  </div>
                  {open && (
                    <ol className="inst-papers">
                      {author.papers.map(({ article, position, total }) => (
                        <li key={articleKey(article)}>
                          <a href={article.url} target="_blank" rel="noreferrer">{article.title}</a>
                          <div className="inst-paper-meta">
                            {[article.journal, article.pub_date, `第 ${position} 作者（共 ${total} 位）`]
                              .filter(Boolean).join(' · ')}
                          </div>
                        </li>
                      ))}
                    </ol>
                  )}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </div>
  )
}
