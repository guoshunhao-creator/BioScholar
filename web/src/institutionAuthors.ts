import type { Article } from './types'

/** 某位作者在一篇论文中的信息 */
export interface AuthorPaper {
  article: Article
  position: number   // 第几作者（从 1 开始）
  total: number      // 作者总数
}

/** 来自指定机构的作者 */
export interface InstitutionAuthor {
  id: string
  name: string
  orcid: string | null
  emails: string[]
  affiliations: string[]   // 匹配到的单位原文
  papers: AuthorPaper[]
}

/** 统一大小写、去掉重音符号，便于比较 */
function normalize(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

/** 拆分输入的机构名称；同一机构的多种写法用分号隔开 */
export function parseInstitutions(input: string): string[] {
  return input.split(/[;；\n]/).map(s => s.trim()).filter(s => s.length >= 2)
}

/** 生成匹配函数：按完整单词匹配，避免 MIT 匹配到 Smith */
function createMatcher(names: string[]): (affiliation: string) => boolean {
  const patterns = names.map(name => {
    const escaped = normalize(name).replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+')
    return new RegExp(`(?<![\\p{L}\\p{N}])${escaped}(?![\\p{L}\\p{N}])`, 'u')
  })
  return affiliation => {
    const text = normalize(affiliation)
    return patterns.some(p => p.test(text))
  }
}

/** 姓名的比较用键：忽略姓与名的先后顺序（各数据源写法不同） */
function nameKey(name: string): string {
  return normalize(name).replace(/[-.']/g, '').split(/[\s,]+/).filter(Boolean).sort().join(' ')
}

/** 找出文献中来自指定机构的作者，按论文数从多到少排列 */
export function findInstitutionAuthors(articles: Article[], input: string): InstitutionAuthor[] {
  const names = parseInstitutions(input)
  if (names.length === 0) return []
  const matches = createMatcher(names)

  const hits: { article: Article; index: number; key: string; affiliations: string[] }[] = []
  const orcidsByName = new Map<string, Set<string>>()
  for (const article of articles) {
    const affiliations = article.affiliations ?? []
    const matchedIds = new Set(affiliations.flatMap((a, i) => matches(a) ? [i] : []))
    if (matchedIds.size === 0) continue
    ;(article.author_details ?? []).forEach((detail, index) => {
      const own = detail.affiliation_ids.filter(i => matchedIds.has(i)).map(i => affiliations[i])
      if (own.length === 0) return
      const key = nameKey(detail.name)
      hits.push({ article, index, key, affiliations: own })
      if (detail.orcid) {
        if (!orcidsByName.has(key)) orcidsByName.set(key, new Set())
        orcidsByName.get(key)!.add(detail.orcid)
      }
    })
  }

  const authors = new Map<string, InstitutionAuthor>()
  for (const { article, index, key, affiliations } of hits) {
    const detail = article.author_details![index]
    // 同名者 ORCID 不同时是不同的人，分开列；只有一个 ORCID 时，没写 ORCID 的论文也归到此人
    const orcids = orcidsByName.get(key)
    const orcid = detail.orcid ?? (orcids?.size === 1 ? [...orcids][0] : null)
    const id = `${key}|${orcid ?? ''}`
    let author = authors.get(id)
    if (!author) {
      author = { id, name: detail.name, orcid, emails: [], affiliations: [], papers: [] }
      authors.set(id, author)
    }
    if (detail.email && !author.emails.includes(detail.email)) author.emails.push(detail.email)
    for (const a of affiliations) {
      if (!author.affiliations.includes(a)) author.affiliations.push(a)
    }
    if (!author.papers.some(p => p.article === article)) {
      author.papers.push({ article, position: index + 1, total: article.author_details!.length })
    }
  }
  return [...authors.values()].sort(
    (a, b) => b.papers.length - a.papers.length || a.name.localeCompare(b.name),
  )
}

// 依次优先取大学、其他机构、企业所在的片段
const INSTITUTION_PATTERNS = [
  /\b(universit|universid|università|université)/i,
  /\b(institut|academy|hospital|college|clinic|polytechnic|cancer center|medical center)/i,
  /\b(inc|ltd|llc|gmbh|corp|pharmaceuticals?|therapeutics|biotech\w*|biosciences?)\b/i,
]

/** 统计文献中出现最多的机构，作为可点选的建议 */
export function topInstitutions(articles: Article[], limit: number): { name: string; count: number }[] {
  const counts = new Map<string, { name: string; count: number }>()
  for (const article of articles) {
    const seen = new Set<string>()
    for (const affiliation of article.affiliations ?? []) {
      const parts = affiliation
        .replace(/,\s*(?=(?:inc|ltd|llc|co|corp)\b)/gi, ' ')   // “Roche, Ltd.” 视为一个名称
        .split(',')
        .map(s => s.trim().replace(/^the\s+/i, ''))
      let name: string | undefined
      for (const pattern of INSTITUTION_PATTERNS) {
        name = parts.find(p => pattern.test(p) && p.length <= 80)
        if (name) break
      }
      if (!name) continue
      const key = normalize(name)
      if (seen.has(key)) continue
      seen.add(key)
      const entry = counts.get(key)
      if (entry) entry.count += 1
      else counts.set(key, { name, count: 1 })
    }
  }
  return [...counts.values()].sort((a, b) => b.count - a.count).slice(0, limit)
}
