"""顶级期刊检索源

通过 PubMed Entrez API 专门检索 Nature、Science、Cell 等顶级期刊。
内部复用 PubMedSource，在查询中追加期刊过滤条件。
返回的文献 source 标记为 "pubmed"，与普通 PubMed 结果共用 DOI 去重。
"""

import logging
from typing import Optional

from bioscholars.models.article import Article
from bioscholars.sources.pubmed import PubMedSource

logger = logging.getLogger(__name__)

# 顶级期刊列表（PubMed Journal 字段值）
TOP_JOURNALS = [
    # Nature 系列
    "Nature",
    "Nature Medicine",
    "Nature Biotechnology",
    "Nature Immunology",
    "Nature Cell Biology",
    "Nature Genetics",
    "Nature Methods",
    "Nature Chemical Biology",
    "Nature Structural & Molecular Biology",
    "Nature Reviews Drug Discovery",
    "Nature Reviews Immunology",
    "Nature Reviews Cancer",
    "Nature Communications",
    # Science 系列
    "Science",
    "Science Translational Medicine",
    "Science Immunology",
    "Science Advances",
    # Cell 系列
    "Cell",
    "Cell Reports",
    "Cell Host & Microbe",
    "Cell Stem Cell",
    "Molecular Cell",
    "Immunity",
    "Cancer Cell",
    # 其他顶级
    "The New England Journal of Medicine",
    "The Lancet",
    "JAMA",
]


def _build_journal_filter() -> str:
    """构造 PubMed 期刊过滤查询片段"""
    parts = [f'"{j}"[Journal]' for j in TOP_JOURNALS]
    return "(" + " OR ".join(parts) + ")"


class TopJournalSource(PubMedSource):
    """顶级期刊检索源，复用 PubMed Entrez API"""

    @property
    def name(self) -> str:
        return "top_journals"

    def _wrap_query(self, query: str) -> str:
        """search() / search_page() 继承自 PubMedSource，检索前经此追加期刊条件"""
        return f"({query}) AND {_build_journal_filter()}"

    async def search_basic(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        filtered_query = self._wrap_query(query)
        logger.info("TopJournals 快速查询: %s", filtered_query)

        pmids = await self._esearch(filtered_query, max_results, date_from, date_to)
        if not pmids:
            logger.info("TopJournals: 未找到匹配文献")
            return []
        logger.info("TopJournals: 找到 %d 篇文献，获取基本信息...", len(pmids))
        return await self._esummary(pmids)
