"""贴题程度：文献是以检索的主题为重点，还是只顺带提到

数据源只判断“有没有出现”，摘要末尾提一句 AI 的临床论文也会命中。这里把检索式最外层用 AND
连接的每一部分看作一个主题，按其关键词出现的位置和次数打分，再取各主题的平均值（0-100）。
"""

import re
from typing import Optional

from bioscholars.models.article import Article
from bioscholars.sources.base import parse_terms
from bioscholars.sources.boolean_query import Node, all_of, is_boolean, parse_boolean

_MENTION_SCORES = {0: 0.25, 1: 0.25, 2: 0.4}   # 摘要中出现的次数 → 得分（0 次即经主题词等命中）
_REPEATED_SCORE = 0.7    # 摘要中出现 3 次以上
_KEYWORD_SCORE = 0.6     # 出现在关键词中


def _positive_terms(node: Node) -> list[str]:
    """其中的关键词，不含 NOT 排除的"""
    if node.op == "not":
        return []
    if node.op == "term":
        return [node.text]
    return [t for item in node.items for t in _positive_terms(item)]


def _term_pattern(term: str) -> str:
    words = [re.escape(w).replace(r"\*", r"\w*") for w in re.split(r"[\s-]+", term) if w.strip("*")]
    text = r"[\s-]+".join(words)
    if not words:
        return ""
    # AI、CDR 等缩写区分大小写
    if re.fullmatch(r"[A-Z0-9]{2,5}", term):
        return f"{text}s?"
    return f"(?i:{text}s?)"


class TopicScorer:
    """按一条检索式给文献打分"""

    def __init__(self, query: str):
        node: Optional[Node] = (
            parse_boolean(query) if is_boolean(query) else all_of(parse_terms(query))
        )
        groups = node.items if node and node.op == "and" else [node] if node else []
        self._patterns: list[re.Pattern] = []
        for group in groups:
            parts = [p for p in map(_term_pattern, _positive_terms(group)) if p]
            if parts:
                self._patterns.append(re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)"))

    def score(self, article: Article) -> Optional[int]:
        """贴题程度（0-100）；检索式中没有可用的关键词时返回 None"""
        if not self._patterns:
            return None
        total = 0.0
        for pattern in self._patterns:
            if pattern.search(article.title):
                total += 1
                continue
            count = len(pattern.findall(article.abstract))
            value = _MENTION_SCORES.get(count, _REPEATED_SCORE)
            if any(pattern.search(k) for k in article.keywords):
                value = max(value, _KEYWORD_SCORE)
            total += value
        return round(total / len(self._patterns) * 100)
