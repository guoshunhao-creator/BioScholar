"""USPTO Open Data Portal (ODP) API 数据源

对接 USPTO 新一代统一数据平台，检索美国专利申请数据。
API 文档: https://data.uspto.gov/apis/getting-started
"""

import logging
from datetime import date
from typing import Optional

import httpx

from bioscholars.models.article import Article
from bioscholars.sources.base import DataSource

logger = logging.getLogger(__name__)

ODP_BASE = "https://api.uspto.gov/api/v1/patent/applications/search"


class USPTOODPSource(DataSource):
    """USPTO Open Data Portal 数据源（专利申请数据）"""

    def __init__(self, api_key: Optional[str] = None):
        self._api_key = api_key

    @property
    def name(self) -> str:
        return "uspto_odp"

    async def search(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        if not self._api_key:
            logger.warning("USPTO ODP: 未配置 API Key，跳过专利检索")
            return []

        # 构建查询
        q = f"inventionTitle:({query})"

        params: dict = {
            "q": q,
            "sort": "filingDate desc",
            "offset": 0,
            "limit": min(max_results, 50),
        }
        if date_from and date_to:
            params["rangeFilters"] = f"filingDate {date_from}:{date_to}"
        elif date_from:
            params["rangeFilters"] = f"filingDate {date_from}:2099-12-31"
        elif date_to:
            params["rangeFilters"] = f"filingDate 2001-01-01:{date_to}"

        headers = {
            "X-API-KEY": self._api_key,
            "accept": "application/json",
        }

        async with httpx.AsyncClient(timeout=30) as client:
            try:
                resp = await client.get(ODP_BASE, params=params, headers=headers)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as e:
                logger.error("USPTO ODP API 请求失败 (HTTP %s): %s", e.response.status_code, e)
                return []
            except Exception as e:
                logger.error("USPTO ODP API 请求异常: %s", e)
                return []

        results = data.get("results", [])
        if not results:
            # ODP 返回格式可能不同，尝试其他路径
            results = data.get("patentFileWrapperDataBag", [])
            if isinstance(results, dict):
                results = [results]

        logger.info("USPTO ODP: 找到 %d 项专利申请", len(results))
        return [self._to_article(r) for r in results]

    def _to_article(self, record: dict) -> Article:
        """将 ODP 专利申请数据映射为 Article 模型"""
        app_number = record.get("applicationNumberText", "")
        patent_number = record.get("patentNumber", "")

        # 日期
        pub_date = None
        date_str = record.get("filingDate", "")
        if date_str:
            try:
                pub_date = date.fromisoformat(date_str)
            except ValueError:
                pass

        # 申请人/专利权人
        assignee = record.get("assigneeEntityName", "")
        applicant = record.get("firstApplicantName", "")
        authors = [applicant] if applicant else []
        journal = f"USPTO Application | {assignee}" if assignee else "USPTO Application"

        # 构建 URL
        if patent_number:
            url = f"https://patents.google.com/patent/{patent_number}"
        else:
            url = f"https://patents.google.com/patent/US{app_number}"

        return Article(
            source="uspto_odp",
            source_id=app_number,
            title=record.get("inventionTitle", ""),
            authors=authors,
            abstract="",  # ODP 基础搜索不返回摘要
            journal=journal,
            pub_date=pub_date,
            doi=None,
            url=url,
            keywords=[],
            patent_number=patent_number or None,
        )
