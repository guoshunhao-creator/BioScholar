"""数据源抽象基类"""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from bioscholars.models.article import Article
from bioscholars.sources.boolean_query import SCOPE_TITLE_ABSTRACT
from bioscholars.sources.filters import SearchFilter


_MAX_TERMS = 8   # 参与检索的关键词上限
_STOPWORDS = {"and", "or", "not", "the", "of", "in", "for", "with", "to", "on", "a", "an"}


def parse_terms(query: str) -> list[str]:
    """将查询拆为关键词；双引号内的词组保持完整"""
    terms: list[str] = []
    seen: set[str] = set()
    for phrase, word in re.findall(r'"([^"]+)"|([^\s"()]+)', query):
        term = (phrase or word).strip(" ,;，；")
        key = term.lower()
        if len(term) < 2 or key in seen or (word and key in _STOPWORDS):
            continue
        seen.add(key)
        terms.append(term)
    return terms[:_MAX_TERMS]


def relax_levels(terms: list[str]) -> list[list[str]]:
    """逐步放宽的关键词组合：全部 → 前 3/4 → 前一半（靠后的词通常较次要）"""
    n = len(terms)
    sizes = sorted({n, -(-n * 3 // 4), -(-n // 2)}, reverse=True)
    return [terms[:size] for size in sizes if size > 0]


@dataclass
class SearchPage:
    """一页检索结果"""
    articles: list[Article]
    total: Optional[int] = None    # 命中总数，None 表示该数据源不提供
    cursor: Optional[str] = None   # 下一页的位置，None 表示没有更多（或不支持翻页）


class DataSource(ABC):
    """所有数据源的抽象基类，定义统一的检索接口"""

    supports_filters = False   # 是否支持时间以外的筛选条件

    @property
    @abstractmethod
    def name(self) -> str:
        """数据源名称"""
        ...

    @abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        """
        执行文献检索。

        Args:
            query: 检索关键词
            max_results: 最大返回数量
            date_from: 起始日期 (YYYY-MM-DD)
            date_to: 截止日期 (YYYY-MM-DD)

        Returns:
            标准化的 Article 列表
        """
        ...

    async def search_page(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        cursor: Optional[str] = None,
        sort: str = "relevance",
        filters: Optional[list[SearchFilter]] = None,
        scope: str = SCOPE_TITLE_ABSTRACT,
    ) -> SearchPage:
        """检索一页；cursor 为上一页返回的位置，sort 为优先获取的依据（见 ranking.SORT_OPTIONS）

        scope 为关键词的检索范围（见 boolean_query.SCOPE_LABELS）。缺省实现不支持翻页、依据与范围。
        """
        if cursor:
            return SearchPage([])
        return SearchPage(await self.search(query, max_results, date_from, date_to))
