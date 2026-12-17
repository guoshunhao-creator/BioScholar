"""bioRxiv 预印本数据源（经 Europe PMC / OpenAlex 检索）

bioRxiv 官方 API 只能按日期逐页列出，不支持关键词检索，因此使用收录了 bioRxiv 的第三方服务，
两者都支持关键词、日期与相关性排序：
1. Europe PMC（首选）: https://europepmc.org/RestfulWebService
2. OpenAlex（Europe PMC 故障时自动改用）: https://docs.openalex.org
   无需 Key，但每天约 100 次免费请求（同一 IP 共用）
"""

import asyncio
import html
import logging
import re
import time
from datetime import date
from typing import Awaitable, Callable, Optional

import httpx

from bioscholars.models.article import Article, build_author_details
from bioscholars.sources.base import DataSource, SearchPage, parse_terms, relax_levels
from bioscholars.sources.boolean_query import (
    SCOPE_TITLE, SCOPE_TITLE_ABSTRACT, Node, all_of, is_boolean, parse_boolean, render,
)
from bioscholars.sources.filters import SearchFilter, preprint_conflict, to_epmc, to_openalex, values_of
from bioscholars.sources.ranking import SORT_BALANCED, SORT_DATE

logger = logging.getLogger(__name__)

EUROPEPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

OPENALEX_URL = "https://api.openalex.org/works"
OPENALEX_BIORXIV_ID = "S4306402567"   # OpenAlex 中 bioRxiv 的来源编号

_RETRY_WAITS = [2]         # 429 / 5xx / 网络错误时每次重试前的等待秒数
_EPMC_PAUSE = 1800         # Europe PMC 故障后，多少秒内直接用 OpenAlex，免得每次检索都白等
_MAX_PAGE_SIZE = 1000      # Europe PMC 单次最多返回条数
_OPENALEX_PAGE_SIZE = 200  # OpenAlex 单次最多返回条数
_OPENALEX_LIMIT = 10000    # OpenAlex 免 Key 时最多能翻到的条数

_epmc_retry_at = 0.0       # 在此时间之前不再尝试 Europe PMC


def clean_markup(text: str) -> str:
    """去掉标题 / 摘要里的 HTML 标签与实体"""
    # 小标题和段落转为换行，其余标签（斜体、上下标等）直接去掉
    text = re.sub(r"</?(?:h\d|p|br|sec|title)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = html.unescape(text)
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


class BioRxivSource(DataSource):
    """bioRxiv 预印本数据源"""

    supports_filters = True

    def __init__(self):
        self.progress_callback: Optional[Callable[[str], Awaitable[None]]] = None

    @property
    def name(self) -> str:
        return "biorxiv"

    async def _emit_progress(self, message: str):
        if self.progress_callback:
            await self.progress_callback(message)

    async def search(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        page = await self.search_page(query, max_results, date_from, date_to)
        return page.articles[:max_results]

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
        """检索一页；cursor 格式为“服务|条件级别|该服务的翻页位置”"""
        filters = filters or []
        if reason := preprint_conflict(filters):
            await self._emit_progress(f"{reason}，已跳过")
            return SearchPage([], 0)

        # 预印本没有期刊影响力：综合与最新按时间排，其余按相关性
        by_date = sort in (SORT_BALANCED, SORT_DATE)
        max_results = min(max(max_results, 1), _MAX_PAGE_SIZE)
        if is_boolean(query):
            # 用户写明了 AND / OR / NOT，严格照办，不放宽
            node = parse_boolean(query)
            levels = [node] if node else []
        else:
            # 普通关键词：先要求全部包含，取完后逐步去掉靠后的词
            levels = [all_of(terms) for terms in relax_levels(parse_terms(query))]
        if not levels:
            await self._emit_progress("检索式中没有可用于预印本的关键词，已跳过")
            return SearchPage([], 0)

        # 预印本没有主题词，除“仅标题”外都在标题和摘要中检索
        if scope == SCOPE_TITLE:
            for term in (t for node in levels for t in node.terms()):
                if not term.tagged:
                    term.title_only = True

        provider, level, mark = "epmc", 0, "*"
        if cursor:
            provider, level_text, mark = cursor.split("|", 2)
            level = int(level_text)
        elif values_of(filters, "affiliation"):
            # Europe PMC 的预印本大多没有单位信息，按机构筛选会漏掉绝大部分
            provider = "openalex"

        global _epmc_retry_at
        if provider == "epmc":
            try:
                if time.monotonic() < _epmc_retry_at:
                    raise ValueError("近期发生过故障，暂不尝试")
                return await self._collect(
                    "epmc", levels, max_results, date_from, date_to, level, mark, by_date, filters
                )
            except (httpx.HTTPStatusError, httpx.TransportError, ValueError) as e:
                logger.warning("Europe PMC 不可用，改用 OpenAlex: %s", e or type(e).__name__)
                if time.monotonic() >= _epmc_retry_at:
                    _epmc_retry_at = time.monotonic() + _EPMC_PAUSE
                await self._emit_progress("Europe PMC 暂时不可用，改用 OpenAlex 检索")
                # 两个服务的翻页位置不通用，从头开始；重复的文献会在入库时去除
                level, mark = 0, "*"
        return await self._collect(
            "openalex", levels, max_results, date_from, date_to, level, mark, by_date, filters
        )

    async def _collect(
        self,
        provider: str,
        levels: list[Node],
        max_results: int,
        date_from: Optional[str],
        date_to: Optional[str],
        level: int,
        mark: str,
        by_date: bool,
        filters: list[SearchFilter],
    ) -> SearchPage:
        """从指定服务取够 max_results 篇"""
        size = max_results if provider == "epmc" else min(max_results, _OPENALEX_PAGE_SIZE)
        if provider == "openalex" and ":" in mark:
            # 按页码翻页，沿用首次请求的每页条数，否则位置会错开
            size = int(mark.split(":")[1])
        articles: list[Article] = []
        seen: set[str] = set()
        total = 0
        while level < len(levels) and len(articles) < max_results:
            if level > 0 and mark == "*":
                await self._emit_progress(
                    f"符合条件的已取完，放宽为只要求包含: {'、'.join(t.text for t in levels[level].terms())}"
                )
            try:
                if provider == "epmc":
                    search = self._build_query(levels[level], date_from, date_to) + to_epmc(filters)
                    items, total, next_mark = await self._request(search, size, mark, by_date)
                    page = [self._to_article(item) for item in items]
                else:
                    search = ",".join([
                        self._build_openalex_filter(levels[level], date_from, date_to),
                        *to_openalex(filters),
                    ])
                    items, total, next_mark = await self._request_openalex(search, size, mark, by_date)
                    page = [self._openalex_to_article(item) for item in items]
            except Exception as e:
                if not articles:
                    raise
                # 已有部分结果时先返回，“加载更多”会从当前位置继续
                await self._emit_progress(f"后续结果获取失败（{e}），先返回已取得的部分")
                break
            for article in page:
                if article.source_id not in seen:
                    seen.add(article.source_id)
                    articles.append(article)
            if len(items) < size or not next_mark or next_mark == mark:
                level, mark = level + 1, "*"   # 当前条件已取完
            else:
                mark = next_mark

        logger.info("bioRxiv（%s）: 命中 %d 篇，本次取得 %d 篇", provider, total, len(articles))
        return SearchPage(
            articles, total, f"{provider}|{level}|{mark}" if level < len(levels) else None
        )

    @staticmethod
    def _build_openalex_filter(
        node: Node,
        date_from: Optional[str],
        date_to: Optional[str],
    ) -> str:
        """构造 OpenAlex 的 filter 参数；最外层的每个“且”单独成一个条件"""
        # 预印本正式发表后，主要来源会变成期刊，因此要查所有版本的来源
        parts = [f"locations.source.id:{OPENALEX_BIORXIV_ID}"]
        for item in node.items if node.op == "and" else [node]:
            terms = item.terms()
            name = "title" if all(t.title_only for t in terms) else "title_and_abstract"
            # 通配符只能用于不做词形还原的 exact 字段，且不能放在引号里
            exact = any(re.fullmatch(r"[\w-]{3,}\*", t.text) for t in terms)

            def write(term: Node) -> str:
                if re.fullmatch(r"[\w-]{3,}\*", term.text):
                    return term.text
                return '"' + re.sub(r"[()*\s]+", " ", term.text).strip() + '"'

            parts.append(f"{name}.search{'.exact' if exact else ''}:{render(item, write)}")
        if date_from:
            parts.append(f"from_publication_date:{date_from}")
        if date_to:
            parts.append(f"to_publication_date:{date_to}")
        return ",".join(parts)

    async def _request_openalex(
        self, search: str, page_size: int, cursor_mark: str, by_date: bool = False
    ) -> tuple[list[dict], int, Optional[str]]:
        """请求 OpenAlex（默认按相关性排序），返回 (结果, 命中总数, 下一页位置)

        位置格式为“页码:每页条数”。不用其 cursor 翻页，因为那需要 API Key。
        """
        page = 1 if cursor_mark == "*" else int(cursor_mark.split(":")[0])
        params = {"filter": search, "per-page": str(page_size), "page": str(page)}
        if by_date:
            params["sort"] = "publication_date:desc"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(OPENALEX_URL, params=params)
            if resp.status_code == 429 or resp.status_code >= 500:
                await asyncio.sleep(2)
                resp = await client.get(OPENALEX_URL, params=params)
        if resp.status_code == 429:
            raise RuntimeError("Europe PMC 故障，且 OpenAlex 请求过于频繁或今天的免费次数已用完，请稍后再试")
        if resp.status_code >= 400:
            raise RuntimeError(f"Europe PMC 与 OpenAlex 均不可用（OpenAlex HTTP {resp.status_code}）")
        body = resp.json()
        total = int(body.get("meta", {}).get("count") or 0)
        has_more = page * page_size < min(total, _OPENALEX_LIMIT)
        return (
            body.get("results", []),
            total,
            f"{page + 1}:{page_size}" if has_more else None,
        )

    def _openalex_to_article(self, item: dict) -> Article:
        """将 OpenAlex 返回的数据转为 Article 模型"""
        pub_date = None
        try:
            pub_date = date.fromisoformat(item.get("publication_date") or "")
        except ValueError:
            pass

        # 摘要以“词 → 出现位置”的形式提供，需还原为正文
        positions = [
            (pos, word)
            for word, places in (item.get("abstract_inverted_index") or {}).items()
            for pos in places
        ]
        abstract = " ".join(word for _, word in sorted(positions))

        raw_authors = [
            (
                a["author"]["display_name"],
                # 原文更完整（含院系），没有时用机构名
                a.get("raw_affiliation_strings")
                or [i["display_name"] for i in a.get("institutions", []) if i.get("display_name")],
                a["author"].get("orcid"),
            )
            for a in item.get("authorships", [])
            if (a.get("author") or {}).get("display_name")
        ]
        affiliations, author_details = build_author_details(raw_authors)

        doi, published_in = self._openalex_preprint(item)
        return Article(
            source="biorxiv",
            source_id=doi or item.get("id", ""),
            title=clean_markup(item.get("title") or ""),
            authors=[name for name, _, _ in raw_authors],
            affiliations=affiliations,
            author_details=author_details,
            abstract=clean_markup(abstract),
            journal="bioRxiv (Preprint)" + (f"，已发表于 {published_in}" if published_in else ""),
            pub_date=pub_date,
            doi=doi,
            url=f"https://doi.org/{doi}" if doi else "",
            keywords=[k["display_name"] for k in item.get("keywords", []) if k.get("display_name")],
        )

    @staticmethod
    def _openalex_preprint(item: dict) -> tuple[Optional[str], str]:
        """返回 (预印本的 DOI, 后来正式发表的期刊名)"""
        doi = (item.get("doi") or "").removeprefix("https://doi.org/") or None
        main = (item.get("primary_location") or {}).get("source") or {}
        if main.get("id", "").endswith(OPENALEX_BIORXIV_ID):
            return doi, ""
        for location in item.get("locations") or []:
            if not (location.get("source") or {}).get("id", "").endswith(OPENALEX_BIORXIV_ID):
                continue
            found = re.search(r"10\.\d{4,9}/[^\s?#]+", location.get("landing_page_url") or "")
            if found:
                doi = re.sub(r"v\d+(\.[\w-]+)*$", "", found.group(0))
                break
        return doi, main.get("display_name") or ""

    @staticmethod
    def _build_query(
        node: Node,
        date_from: Optional[str],
        date_to: Optional[str],
    ) -> str:
        """构造 Europe PMC 检索式（在标题或摘要中检索）"""
        def write(term: Node) -> str:
            name = "TITLE" if term.title_only else "TITLE_ABS"
            if re.fullmatch(r"[\w-]{3,}\*", term.text):
                return f"{name}:{term.text}"
            return f'{name}:"{term.text.replace("*", "")}"'

        query = render(node, write)
        parts = ["SRC:PPR", 'PUBLISHER:"bioRxiv"', f"({query})" if node.op == "not" else query]
        if date_from or date_to:
            start = date_from or "2013-01-01"   # bioRxiv 于 2013 年上线
            end = date_to or date.today().isoformat()
            parts.append(f"FIRST_PDATE:[{start} TO {end}]")
        return " AND ".join(parts)

    async def _request(
        self, query: str, page_size: int, cursor_mark: str = "*", by_date: bool = False
    ) -> tuple[list[dict], int, Optional[str]]:
        """请求 Europe PMC（默认按相关性排序），返回 (结果, 命中总数, 下一页位置)

        重试后仍失败则抛出，由调用方提示用户。
        """
        data = {
            "query": query,
            "format": "json",
            "resultType": "core",   # core 才包含摘要
            "pageSize": str(page_size),
            "cursorMark": cursor_mark,
        }
        if by_date:
            data["sort"] = "P_PDATE_D desc"
        async with httpx.AsyncClient(timeout=30) as client:
            for attempt in range(len(_RETRY_WAITS) + 1):
                try:
                    resp = await client.post(f"{EUROPEPMC_SEARCH_URL}POST", data=data)
                    resp.raise_for_status()
                    body = resp.json()
                    return (
                        body.get("resultList", {}).get("result", []),
                        int(body.get("hitCount") or 0),
                        body.get("nextCursorMark"),
                    )
                except httpx.HTTPStatusError as e:
                    code = e.response.status_code
                    if (code != 429 and code < 500) or attempt == len(_RETRY_WAITS):
                        raise
                    reason = f"HTTP {code}"
                except httpx.TransportError as e:
                    if attempt == len(_RETRY_WAITS):
                        raise
                    reason = str(e) or type(e).__name__
                wait = _RETRY_WAITS[attempt]
                logger.warning("Europe PMC 请求失败: %s，%d秒后重试", reason, wait)
                await self._emit_progress(f"请求失败（{reason}），{wait}秒后重试...")
                await asyncio.sleep(wait)
        return [], 0, None

    def _to_article(self, item: dict) -> Article:
        """将 Europe PMC 返回的数据转为 Article 模型"""
        pub_date = None
        try:
            pub_date = date.fromisoformat(item.get("firstPublicationDate", ""))
        except ValueError:
            pass

        raw_authors = [
            (
                a["fullName"],
                [
                    x["affiliation"]
                    for x in a.get("authorAffiliationDetailsList", {}).get("authorAffiliation", [])
                    if x.get("affiliation")
                ],
                (a.get("authorId") or {}).get("value"),
            )
            for a in item.get("authorList", {}).get("author", [])
            if a.get("fullName")
        ]
        authors = [name for name, _, _ in raw_authors]
        affiliations, author_details = build_author_details(raw_authors)
        if not authors:
            raw = item.get("authorString", "").rstrip(".")
            authors = [a.strip() for a in raw.split(",") if a.strip()]

        doi = item.get("doi") or None
        return Article(
            source="biorxiv",
            source_id=doi or item.get("id", ""),
            title=clean_markup(item.get("title", "")),
            authors=authors,
            affiliations=affiliations,
            author_details=author_details,
            abstract=clean_markup(item.get("abstractText", "")),
            journal="bioRxiv (Preprint)",
            pub_date=pub_date,
            doi=doi,
            url=f"https://doi.org/{doi}" if doi else "",
            keywords=item.get("keywordList", {}).get("keyword", []),
        )
