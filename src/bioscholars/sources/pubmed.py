"""PubMed Entrez API 数据源"""

import asyncio
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from typing import Awaitable, Callable, Optional

import httpx

from bioscholars.models.article import Article, build_author_details
from bioscholars.sources.base import DataSource, SearchPage, parse_terms, relax_levels
from bioscholars.sources.boolean_query import SCOPE_TITLE_ABSTRACT, apply_scope, is_boolean
from bioscholars.sources.filters import SearchFilter, loosen_journals, to_pubmed
from bioscholars.sources.ranking import (
    SORT_BALANCED, SORT_DATE, SORT_IMPACT, JournalMetrics, impact_score, priority,
)

logger = logging.getLogger(__name__)

ENTREZ_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# 重试配置
_MAX_RETRIES = 3
_RETRY_BACKOFF = [1, 3, 6]  # 每次重试等待秒数

_ESEARCH_LIMIT = 9999   # PubMed 一个检索式最多只能取到前 9999 篇
_EFETCH_BATCH = 200     # 每次获取详情的篇数
_ESUMMARY_BATCH = 400   # 每次获取基本信息的篇数
_RANK_POOL = 2000       # 按影响力 / 综合排序时，每轮从相关性最高的多少篇里挑选

# 全局限流：NCBI 无 API Key 限 3 次/秒，间隔 ≥ 0.35 秒确保安全
_rate_lock = asyncio.Lock()
_last_request_time: float = 0.0
_MIN_INTERVAL = 0.35  # 秒


class PubMedSource(DataSource):
    """PubMed Entrez E-utilities 数据源"""

    supports_filters = True

    def __init__(self, api_key: Optional[str] = None, metrics: Optional[JournalMetrics] = None):
        self._api_key = api_key
        self._metrics = metrics or JournalMetrics()
        # 最近一次检索中 PubMed 不认识的短语与单词
        self._unknown_phrases: list[str] = []
        self._unknown_words: set[str] = set()
        self.progress_callback: Optional[Callable[[str], Awaitable[None]]] = None

    def _wrap_query(self, query: str) -> str:
        """检索前对检索式的附加处理，供子类追加条件"""
        return query

    async def _throttle(self) -> None:
        """全局限流，确保两次请求间隔 ≥ _MIN_INTERVAL"""
        global _last_request_time
        async with _rate_lock:
            now = time.monotonic()
            elapsed = now - _last_request_time
            if elapsed < _MIN_INTERVAL:
                await asyncio.sleep(_MIN_INTERVAL - elapsed)
            _last_request_time = time.monotonic()

    async def _request_with_retry(
        self, client: httpx.AsyncClient, url: str, params: dict, timeout: float = 30,
        post: bool = False,
    ) -> httpx.Response:
        """发送请求，限流 + 遇到 429/5xx 时指数退避重试"""
        for attempt in range(_MAX_RETRIES + 1):
            await self._throttle()
            if post:   # 编号较多时 URL 会超长，需用 POST
                resp = await client.post(url, data=params, timeout=timeout)
            else:
                resp = await client.get(url, params=params, timeout=timeout)
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < _MAX_RETRIES:
                    wait = _RETRY_BACKOFF[attempt]
                    logger.warning(
                        "PubMed API %d，%d秒后重试 (第%d次)",
                        resp.status_code, wait, attempt + 1,
                    )
                    await asyncio.sleep(wait)
                    continue
            resp.raise_for_status()
            return resp
        # 不会到达这里，但为类型安全
        resp.raise_for_status()
        return resp

    @property
    def name(self) -> str:
        return "pubmed"

    async def search(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        page = await self.search_page(query, max_results, date_from, date_to)
        return page.articles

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
        """检索一页

        cursor 为 JSON：q 放宽后的检索词、start 下一批的起始位置、total 命中总数、
        ids 已排好次序但尚未获取的 PMID。
        """
        relaxed, start, total, ids = self._parse_cursor(cursor)
        clause = to_pubmed(filters or [])

        def compose(text: str) -> str:
            wrapped = self._wrap_query(apply_scope(text, scope))
            return f"({wrapped}){clause}" if clause else wrapped

        if not ids:
            ranked = sort in (SORT_BALANCED, SORT_IMPACT)
            count = min(_RANK_POOL if ranked else max_results, _ESEARCH_LIMIT - start)
            esort = "pub_date" if sort == SORT_DATE else "relevance"
            ids, total = await self._esearch_page(
                compose(relaxed or query), count, date_from, date_to, start, esort
            )

            # 只检查筛选条件里的名称；检索词本身由 PubMed 自行匹配
            unknown = [p for p in self._unknown_phrases if p in clause]
            if any(p.endswith("[Journal]") for p in unknown):
                clause = loosen_journals(clause, unknown)
                ids, total = await self._esearch_page(
                    compose(relaxed or query), count, date_from, date_to, start, esort
                )
                # 放宽后仍有单词无法识别的，才算写错
                unknown = [
                    p for p in unknown
                    if not p.endswith("[Journal]")
                    or self._unknown_words & set(re.findall(r"\w+", p.lower()))
                ]
            if unknown and not cursor:
                names = "、".join(re.sub(r'"|\[.*?\]', "", p) for p in unknown)
                await self._emit_progress(f"PubMed 中没有这些名称，请检查写法: {names}")

            # 输入的是多个普通关键词、且没有一篇同时包含它们时，逐步去掉靠后的词再试；
            # 用户自己写了 AND / OR / [字段] 等语法时不改动
            if not total and not cursor and not unknown and not is_boolean(query):
                for terms in relax_levels(parse_terms(query))[1:]:
                    relaxed = " ".join(f'"{t}"' if " " in t else t for t in terms)
                    await self._emit_progress(
                        f"没有同时包含所有关键词的文献，放宽为只要求包含: {'、'.join(terms)}"
                    )
                    ids, total = await self._esearch_page(
                        compose(relaxed), count, date_from, date_to, 0, esort
                    )
                    if total:
                        break
            start += len(ids)
            # 一次能全部取完时，不需要挑选
            if ranked and len(ids) > max_results:
                ids = await self._rank(ids, sort)

        if not ids:
            logger.info("PubMed: 未找到匹配文献")
            return SearchPage([], total)

        current, rest = ids[:max_results], ids[max_results:]
        logger.info("PubMed: 命中 %d 篇，正在获取 %d 篇详情...", total, len(current))
        articles: list[Article] = []
        for i in range(0, len(current), _EFETCH_BATCH):
            articles.extend(await self._efetch(current[i:i + _EFETCH_BATCH]))
        await self._add_journal_metrics(articles)

        has_more = bool(rest) or start < min(total, _ESEARCH_LIMIT)
        next_cursor = json.dumps({"q": relaxed, "start": start, "total": total, "ids": rest})
        return SearchPage(articles, total, next_cursor if has_more else None)

    @staticmethod
    def _parse_cursor(cursor: Optional[str]) -> tuple[str, int, int, list[str]]:
        if not cursor:
            return "", 0, 0, []
        if cursor.startswith("{"):
            data = json.loads(cursor)
            return data["q"], data["start"], data["total"], data["ids"]
        # 旧格式：“起始位置”或“起始位置|放宽后的检索词”
        start, _, relaxed = cursor.partition("|")
        return relaxed, int(start), 0, []

    async def _emit_progress(self, message: str) -> None:
        if self.progress_callback:
            await self.progress_callback(message)

    async def _rank(self, pmids: list[str], sort: str) -> list[str]:
        """按期刊影响力或综合得分排列；取不到所需信息时保持相关性次序"""
        await self._emit_progress(f"正在比较 {len(pmids)} 篇文献，挑选优先获取的...")
        limit = asyncio.Semaphore(3)

        async def fetch(batch: list[str]) -> dict:
            params: dict = {"db": "pubmed", "id": ",".join(batch), "retmode": "json"}
            if self._api_key:
                params["api_key"] = self._api_key
            async with limit, httpx.AsyncClient() as client:
                resp = await self._request_with_retry(
                    client, f"{ENTREZ_BASE}/esummary.fcgi", params, timeout=60, post=True
                )
            return resp.json().get("result", {})

        try:
            parts = await asyncio.gather(*(
                fetch(pmids[i:i + _ESUMMARY_BATCH])
                for i in range(0, len(pmids), _ESUMMARY_BATCH)
            ))
        except Exception as e:
            logger.warning("PubMed 获取基本信息失败: %s", e)
            await self._emit_progress("暂时无法比较，本次改按相关性获取")
            return pmids

        summaries = {pmid: item for part in parts for pmid, item in part.items() if pmid != "uids"}
        issns = {p: (s.get("essn") or s.get("issn")) for p, s in summaries.items()}
        metrics, ok = await self._metrics.lookup(issns.values())
        if not ok:
            await self._emit_progress("部分期刊的影响力暂时无法获取，排序可能不准确")

        # 传入的次序即 PubMed 的相关性次序，用作贴题程度
        topic = {pmid: 1 - i / len(pmids) for i, pmid in enumerate(pmids)}

        def score(pmid: str) -> float:
            pub_date = None
            try:
                # 格式: 2021/12/02 00:00
                text = summaries.get(pmid, {}).get("sortpubdate", "")[:10]
                pub_date = date.fromisoformat(text.replace("/", "-"))
            except ValueError:
                pass
            return priority(sort, pub_date, impact_score(metrics.get(issns.get(pmid) or "")), topic[pmid])

        return sorted(pmids, key=score, reverse=True)

    async def _add_journal_metrics(self, articles: list[Article]) -> None:
        """为文献补上期刊影响力（查不到则留空）"""
        metrics, _ = await self._metrics.lookup(a.issn for a in articles)
        for article in articles:
            found = metrics.get(article.issn or "")
            if found:
                article.journal_impact = impact_score(found)
                article.journal_citedness = round(found[0], 1)
                article.journal_h_index = found[1]

    async def search_basic(
        self,
        query: str,
        max_results: int = 20,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> list[Article]:
        """快速检索：仅返回基本信息（标题/作者/期刊/日期），不含摘要"""
        pmids = await self._esearch(query, max_results, date_from, date_to)
        if not pmids:
            logger.info("PubMed: 未找到匹配文献")
            return []
        logger.info("PubMed: 找到 %d 篇文献，获取基本信息...", len(pmids))
        return await self._esummary(pmids)

    async def fetch_details(self, pmids: list[str]) -> list[Article]:
        """获取指定 PMID 的完整详情（含摘要）"""
        if not pmids:
            return []
        logger.info("PubMed: 获取 %d 篇文献的详情...", len(pmids))
        return await self._efetch(pmids)

    async def _esearch(
        self,
        query: str,
        max_results: int,
        date_from: Optional[str],
        date_to: Optional[str],
    ) -> list[str]:
        """通过 esearch 获取 PMID 列表"""
        pmids, _ = await self._esearch_page(query, max_results, date_from, date_to)
        return pmids

    async def _esearch_page(
        self,
        query: str,
        max_results: int,
        date_from: Optional[str],
        date_to: Optional[str],
        start: int = 0,
        sort: str = "relevance",
    ) -> tuple[list[str], int]:
        """通过 esearch 获取从 start 开始的 PMID 列表与命中总数"""
        params: dict = {
            "db": "pubmed",
            "term": query,
            "retstart": start,
            "retmax": max_results,
            "retmode": "json",
            "sort": sort,
        }
        if self._api_key:
            params["api_key"] = self._api_key
        if date_from or date_to:
            # mindate 与 maxdate 必须同时提供才生效
            params["mindate"] = (date_from or "1800-01-01").replace("-", "/")
            params["maxdate"] = (date_to or "3000-12-31").replace("-", "/")
            params["datetype"] = "pdat"

        async with httpx.AsyncClient() as client:
            resp = await self._request_with_retry(
                client, f"{ENTREZ_BASE}/esearch.fcgi", params, timeout=30
            )
            data = resp.json()

        result = data.get("esearchresult", {})
        if result.get("ERROR"):
            raise RuntimeError(f"PubMed 返回错误: {result['ERROR']}")
        self._unknown_phrases = (result.get("warninglist") or {}).get("quotedphrasesnotfound") or []
        not_found = (result.get("errorlist") or {}).get("phrasesnotfound") or []
        self._unknown_words = {w for p in not_found for w in re.findall(r"\w+", p.lower())}
        return result.get("idlist", []), int(result.get("count") or 0)

    async def _esummary(self, pmids: list[str]) -> list[Article]:
        """通过 esummary 批量获取文献基本信息（无摘要，速度快）"""
        params: dict = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "json",
        }
        if self._api_key:
            params["api_key"] = self._api_key

        async with httpx.AsyncClient() as client:
            resp = await self._request_with_retry(
                client, f"{ENTREZ_BASE}/esummary.fcgi", params, timeout=30
            )
            data = resp.json()

        result_data = data.get("result", {})
        articles = []
        for pmid in pmids:
            item = result_data.get(pmid)
            if not item:
                continue
            articles.append(self._parse_summary(pmid, item))
        return articles

    def _parse_summary(self, pmid: str, item: dict) -> Article:
        """解析 esummary 返回的单篇文献数据"""
        # 作者
        authors = []
        for author in item.get("authors", []):
            name = author.get("name", "")
            if name:
                authors.append(name)

        # 日期
        pub_date = None
        date_str = item.get("pubdate", "")
        if date_str:
            try:
                # 格式可能是 "2024 Jan 15" 或 "2024 Jan" 或 "2024"
                parts = date_str.split()
                year = int(parts[0])
                month_map = {
                    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4,
                    "May": 5, "Jun": 6, "Jul": 7, "Aug": 8,
                    "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
                }
                month = month_map.get(parts[1], 1) if len(parts) > 1 else 1
                day = int(parts[2]) if len(parts) > 2 else 1
                pub_date = date(year, month, day)
            except (ValueError, IndexError):
                pass

        # DOI
        doi = None
        elocationid = item.get("elocationid", "")
        if elocationid.startswith("doi: "):
            doi = elocationid[5:]

        # 期刊
        journal = item.get("fulljournalname", "") or item.get("source", "")

        return Article(
            source="pubmed",
            source_id=pmid,
            title=item.get("title", ""),
            authors=authors,
            abstract="",  # esummary 不返回摘要
            journal=journal,
            pub_date=pub_date,
            doi=doi,
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            keywords=[],
        )

    async def _efetch(self, pmids: list[str]) -> list[Article]:
        """通过 efetch 批量获取文献详情"""
        params: dict = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "xml",
        }
        if self._api_key:
            params["api_key"] = self._api_key

        async with httpx.AsyncClient() as client:
            resp = await self._request_with_retry(
                client, f"{ENTREZ_BASE}/efetch.fcgi", params, timeout=60
            )

        return self._parse_xml(resp.text)

    def _parse_xml(self, xml_text: str) -> list[Article]:
        """解析 PubMed XML 返回的文献数据"""
        articles = []
        root = ET.fromstring(xml_text)

        for article_elem in root.findall(".//PubmedArticle"):
            try:
                articles.append(self._parse_article(article_elem))
            except Exception as e:
                logger.warning("解析 PubMed 文献失败: %s", e)
                continue

        return articles

    def _parse_article(self, elem: ET.Element) -> Article:
        """解析单篇文献的 XML 元素"""
        medline = elem.find("MedlineCitation")
        article_el = medline.find("Article")

        # PMID
        pmid = medline.findtext("PMID", default="")

        # 标题
        # 标题可能含 <i>、<sup> 等子标签，findtext 只取第一个子标签之前的文字，需用 itertext
        title_el = article_el.find("ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""

        # 摘要
        abstract_parts = []
        abstract_el = article_el.find("Abstract")
        if abstract_el is not None:
            for text_el in abstract_el.findall("AbstractText"):
                label = text_el.get("Label", "")
                text = "".join(text_el.itertext())
                if label:
                    abstract_parts.append(f"{label}: {text}")
                else:
                    abstract_parts.append(text)
        abstract = "\n".join(abstract_parts)

        # 作者
        authors = []
        raw_authors = []
        author_list = article_el.find("AuthorList")
        if author_list is not None:
            for author_el in author_list.findall("Author"):
                last = author_el.findtext("LastName", default="")
                first = author_el.findtext("ForeName", default="")
                if last:
                    name = f"{last} {first}".strip()
                    authors.append(name)
                    raw_authors.append((
                        name,
                        ["".join(el.itertext()) for el in author_el.findall("AffiliationInfo/Affiliation")],
                        author_el.findtext("Identifier[@Source='ORCID']"),
                    ))
        affiliations, author_details = build_author_details(raw_authors)

        # 期刊
        journal_el = article_el.find("Journal")
        journal = ""
        if journal_el is not None:
            journal = journal_el.findtext("Title", default="")

        # 发表日期
        pub_date = self._parse_date(article_el)

        # DOI
        issn = medline.findtext("MedlineJournalInfo/ISSNLinking") or article_el.findtext("Journal/ISSN")

        doi = None
        for id_el in elem.findall(".//ArticleId"):
            if id_el.get("IdType") == "doi":
                doi = id_el.text
                break

        # 关键词
        keywords = []
        for kw_el in medline.findall(".//Keyword"):
            if kw_el.text:
                keywords.append(kw_el.text)

        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

        return Article(
            source="pubmed",
            source_id=pmid,
            title=title,
            authors=authors,
            affiliations=affiliations,
            author_details=author_details,
            abstract=abstract,
            journal=journal,
            issn=issn,
            pub_date=pub_date,
            doi=doi,
            url=url,
            keywords=keywords,
        )

    def _parse_date(self, article_el: ET.Element) -> Optional[date]:
        """尝试从多个位置解析发表日期"""
        # 优先从 ArticleDate 获取
        for date_el in article_el.findall("ArticleDate"):
            year = date_el.findtext("Year")
            month = date_el.findtext("Month", default="1")
            day = date_el.findtext("Day", default="1")
            if year:
                try:
                    return date(int(year), int(month), int(day))
                except (ValueError, TypeError):
                    pass

        # 备选：从 Journal/JournalIssue/PubDate 获取
        pub_date_el = article_el.find(".//Journal/JournalIssue/PubDate")
        if pub_date_el is not None:
            year = pub_date_el.findtext("Year")
            month = pub_date_el.findtext("Month", default="1")
            day = pub_date_el.findtext("Day", default="1")
            if year:
                # 处理月份可能是英文缩写的情况
                month_map = {
                    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4,
                    "May": 5, "Jun": 6, "Jul": 7, "Aug": 8,
                    "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
                }
                if month in month_map:
                    month = str(month_map[month])
                try:
                    return date(int(year), int(month), int(day))
                except (ValueError, TypeError):
                    try:
                        return date(int(year), 1, 1)
                    except (ValueError, TypeError):
                        pass
        return None
