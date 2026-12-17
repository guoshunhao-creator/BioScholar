import type { Article } from './types'

/** 是否只是顺带提到检索词：都不在标题中，摘要里也很少出现（打分见后端 sources/topic.py） */
export function isIncidental(article: Article): boolean {
  return article.topic_score != null && article.topic_score < 40
}
