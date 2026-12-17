import type { Article } from './types'

/** 文献的唯一标识，与后端去重规则一致 */
export function articleKey(a: Article): string {
  return a.patent_number || a.doi || `${a.source}:${a.source_id}`
}
