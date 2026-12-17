"""PatentsView API 数据源

对接 PatentsView PatentSearch API，检索已授权的美国专利。
支持全文搜索和 CPC 分类过滤，适合按主题发现生物医药/抗体相关专利。
API 文档: https://search.patentsview.org/docs/
"""

import json
import logging
from datetime import date
from typing import Optional

import httpx

from bioscholars.models.article import Article
from bioscholars.sources.base import DataSource

logger = logging.getLogger(__name__)

PATENTSVIEW_BASE = "https://search.patentsview.org/api/v1/patent/"


class PatentsViewSource(DataSource):
    """PatentsView API 数据源（已授权美国专利）"""

    def __init__(self, api_key: Optional[str] = None):
        self._api_key = api_key

    @property
    def name(self) -> str:
        return "patentsview"

    async def search(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        if not self._api_key:
            logger.warning("PatentsView: 未配置 API Key，跳过专利检索")
            return []

        # 构建查询条件
        q = self._build_query(query, date_from, date_to)
        fields = [
            "patent_id", "patent_title", "patent_date", "patent_abstract",
            "patent_type", "patent_num_claims",
            "assignees.assignee_organization",
            "inventors.inventor_name_first", "inventors.inventor_name_last",
            "cpcs.cpc_group_id",
        ]
        params = {
            "q": json.dumps(q),
            "f": json.dumps(fields),
            "s": json.dumps([{"patent_date": "desc"}]),
            "o": json.dumps({"size": min(max_results, 100)}),
        }
        headers = {"X-Api-Key": self._api_key}

        async with httpx.AsyncClient(timeout=30) as client:
            try:
                resp = await client.get(PATENTSVIEW_BASE, params=params, headers=headers)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as e:
                logger.error("PatentsView API 请求失败 (HTTP %s): %s", e.response.status_code, e)
                return []
            except Exception as e:
                logger.error("PatentsView API 请求异常: %s", e)
                return []

        patents = data.get("patents", [])
        logger.info("PatentsView: 找到 %d 项专利", len(patents))
        return [self._to_article(p) for p in patents]

    def _build_query(
        self,
        query: str,
        date_from: Optional[str],
        date_to: Optional[str],
    ) -> dict:
        """构建 PatentsView JSON 查询"""
        conditions = [
            {"_text_any": {"patent_abstract": query}},
        ]
        if date_from:
            conditions.append({"_gte": {"patent_date": date_from}})
        if date_to:
            conditions.append({"_lte": {"patent_date": date_to}})

        if len(conditions) == 1:
            return conditions[0]
        return {"_and": conditions}

    def _to_article(self, patent: dict) -> Article:
        """将 PatentsView 专利数据映射为 Article 模型"""
        patent_id = patent.get("patent_id", "")

        # 发明人
        inventors = patent.get("inventors", []) or []
        authors = []
        for inv in inventors:
            first = inv.get("inventor_name_first", "")
            last = inv.get("inventor_name_last", "")
            if last:
                authors.append(f"{last} {first}".strip())

        # 专利权人
        assignees = patent.get("assignees", []) or []
        assignee_names = [a.get("assignee_organization", "") for a in assignees if a.get("assignee_organization")]
        journal = f"US Patent | {', '.join(assignee_names)}" if assignee_names else "US Patent"

        # 日期
        pub_date = None
        date_str = patent.get("patent_date", "")
        if date_str:
            try:
                pub_date = date.fromisoformat(date_str)
            except ValueError:
                pass

        # CPC 分类作为关键词
        cpcs = patent.get("cpcs", []) or []
        keywords = list({c.get("cpc_group_id", "") for c in cpcs if c.get("cpc_group_id")})

        return Article(
            source="patentsview",
            source_id=patent_id,
            title=patent.get("patent_title", ""),
            authors=authors,
            abstract=patent.get("patent_abstract", ""),
            journal=journal,
            pub_date=pub_date,
            doi=None,
            url=f"https://patents.google.com/patent/US{patent_id}",
            keywords=keywords,
            patent_number=f"US{patent_id}",
        )
