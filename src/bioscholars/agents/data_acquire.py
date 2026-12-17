"""DataAcquireAgent - 数据采集 Agent

负责并行调用配置中启用的数据源，
合并去重后返回标准化的文献列表。
封装为 LangChain Tool 供 OrchestratorAgent 调用。
"""

import asyncio
import json
import logging
from datetime import date
from pathlib import Path
from typing import Optional, Callable, Awaitable

from langchain_core.tools import tool

from bioscholars.models.article import Article
from bioscholars.sources.base import DataSource
from bioscholars.sources.biorxiv import BioRxivSource
from bioscholars.sources.pubmed import PubMedSource
from bioscholars.sources.topic import TopicScorer
from bioscholars.sources.ranking import JournalMetrics, sort_articles
from bioscholars.sources.top_journals import TopJournalSource
from bioscholars.sources.patentsview import PatentsViewSource
from bioscholars.sources.uspto_odp import USPTOODPSource

logger = logging.getLogger(__name__)


def _build_sources(
    enabled: list[str],
    ncbi_api_key: Optional[str] = None,
    patentsview_api_key: Optional[str] = None,
    uspto_api_key: Optional[str] = None,
    metrics_file: Optional[Path] = None,
) -> list[DataSource]:
    """根据配置构建启用的数据源实例（metrics_file 为期刊指标的缓存文件）"""
    sources = []
    metrics = JournalMetrics(metrics_file)
    for name in enabled:
        if name == "pubmed":
            sources.append(PubMedSource(api_key=ncbi_api_key, metrics=metrics))
        elif name == "biorxiv":
            sources.append(BioRxivSource())
        elif name == "patentsview":
            sources.append(PatentsViewSource(api_key=patentsview_api_key))
        elif name == "top_journals":
            sources.append(TopJournalSource(api_key=ncbi_api_key, metrics=metrics))
        elif name == "uspto_odp":
            sources.append(USPTOODPSource(api_key=uspto_api_key))
        else:
            logger.warning("未知数据源: %s，跳过", name)
    return sources


async def acquire_articles(
    query: str,
    max_results: int = 20,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    ncbi_api_key: Optional[str] = None,
    patentsview_api_key: Optional[str] = None,
    uspto_api_key: Optional[str] = None,
    enabled_sources: Optional[list[str]] = None,
    log_callback: Optional[Callable[[str, str], Awaitable[None]]] = None,
    query_for_source: Optional[Callable[[str], str]] = None,
    sort: str = "relevance",
    scope: str = "title_abstract",
    metrics_file: Optional[Path] = None,
) -> list[Article]:
    """并行检索启用的数据源，合并去重后返回文献列表

    Args:
        log_callback: 可选日志回调，签名为 async (level, message)，
                      level 为 'info'/'success'/'warning'/'error'
        sort: 优先获取的依据，见 sources/ranking.py
        scope: 关键词的检索范围，见 sources/boolean_query.py
        query_for_source: 可选，按数据源名称给出各自的检索词；不传则都用 query
    """

    async def emit(level: str, message: str):
        logger.info(message)
        if log_callback:
            await log_callback(level, message)

    if enabled_sources is None:
        enabled_sources = ["pubmed", "biorxiv"]

    sources = _build_sources(
        enabled_sources,
        ncbi_api_key=ncbi_api_key,
        patentsview_api_key=patentsview_api_key,
        uspto_api_key=uspto_api_key,
        metrics_file=metrics_file,
    )
    if not sources:
        await emit("warning", "没有可用的数据源")
        return []

    source_names = [s.name for s in sources]
    await emit("info", f"启用数据源: {', '.join(source_names)}")

    # 用包装函数为每个数据源报告进度
    async def search_one(source: DataSource) -> list[Article]:
        await emit("info", f"正在查询 {source.name}...")
        try:
            page = await source.search_page(
                query_for_source(source.name) if query_for_source else query,
                max_results=max_results, date_from=date_from, date_to=date_to,
                sort=sort,
                scope=scope,
            )
            result = page.articles[:max_results]
            scorer = TopicScorer(query_for_source(source.name) if query_for_source else query)
            for article in result:
                article.topic_score = scorer.score(article)
            await emit("success", f"{source.name} 返回 {len(result)} 篇文献")
            return result
        except Exception as e:
            await emit("error", f"{source.name} 检索失败: {e}")
            return []

    # 并行检索
    tasks = [search_one(source) for source in sources]
    results = await asyncio.gather(*tasks)

    # 合并结果
    all_articles: list[Article] = []
    for result in results:
        all_articles.extend(result)

    # 按 DOI / 专利号 / source:id 去重
    seen_keys: set[str] = set()
    unique_articles: list[Article] = []
    for article in all_articles:
        if article.patent_number:
            key = article.patent_number
        elif article.doi:
            key = article.doi
        else:
            key = f"{article.source}:{article.source_id}"
        if key not in seen_keys:
            seen_keys.add(key)
            unique_articles.append(article)

    sort_articles(unique_articles, sort)

    dedup_count = len(all_articles) - len(unique_articles)
    if dedup_count > 0:
        await emit("info", f"合并去重: {len(all_articles)} 篇 → {len(unique_articles)} 篇（去重 {dedup_count} 篇）")
    else:
        await emit("info", f"共获取 {len(unique_articles)} 篇文献（无重复）")

    return unique_articles


async def acquire_articles_basic(
    query: str,
    max_results: int = 20,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    ncbi_api_key: Optional[str] = None,
    patentsview_api_key: Optional[str] = None,
    uspto_api_key: Optional[str] = None,
    enabled_sources: Optional[list[str]] = None,
    log_callback: Optional[Callable[[str, str], Awaitable[None]]] = None,
) -> list[Article]:
    """快速检索：PubMed 系数据源仅返回基本信息（无摘要），其他源返回完整数据"""

    async def emit(level: str, message: str):
        logger.info(message)
        if log_callback:
            await log_callback(level, message)

    if enabled_sources is None:
        enabled_sources = ["pubmed", "biorxiv", "top_journals"]

    sources = _build_sources(
        enabled_sources,
        ncbi_api_key=ncbi_api_key,
        patentsview_api_key=patentsview_api_key,
        uspto_api_key=uspto_api_key,
    )
    if not sources:
        await emit("warning", "没有可用的数据源")
        return []

    source_names = [s.name for s in sources]
    await emit("info", f"启用数据源: {', '.join(source_names)}")

    async def search_one(source: DataSource) -> list[Article]:
        await emit("info", f"正在查询 {source.name}...")
        try:
            # PubMed 系数据源使用快速检索
            if hasattr(source, 'search_basic'):
                result = await source.search_basic(
                    query, max_results=max_results, date_from=date_from, date_to=date_to
                )
            else:
                result = await source.search(
                    query, max_results=max_results, date_from=date_from, date_to=date_to
                )
            await emit("success", f"{source.name} 返回 {len(result)} 篇文献")
            return result
        except Exception as e:
            await emit("error", f"{source.name} 检索失败: {e}")
            return []

    tasks = [search_one(source) for source in sources]
    results = await asyncio.gather(*tasks)

    all_articles: list[Article] = []
    for result in results:
        all_articles.extend(result)

    # 去重
    seen_keys: set[str] = set()
    unique_articles: list[Article] = []
    for article in all_articles:
        if article.patent_number:
            key = article.patent_number
        elif article.doi:
            key = article.doi
        else:
            key = f"{article.source}:{article.source_id}"
        if key not in seen_keys:
            seen_keys.add(key)
            unique_articles.append(article)

    fallback_date = date(1970, 1, 1)
    unique_articles.sort(key=lambda a: a.pub_date or fallback_date, reverse=True)

    dedup_count = len(all_articles) - len(unique_articles)
    if dedup_count > 0:
        await emit("info", f"合并去重: {len(all_articles)} 篇 → {len(unique_articles)} 篇（去重 {dedup_count} 篇）")
    else:
        await emit("info", f"共获取 {len(unique_articles)} 篇文献（无重复）")

    return unique_articles


async def fetch_article_details(
    articles: list[Article],
    ncbi_api_key: Optional[str] = None,
    log_callback: Optional[Callable[[str, str], Awaitable[None]]] = None,
) -> list[Article]:
    """为指定文献获取详情（摘要）。仅 PubMed 系文献需要此操作。"""

    async def emit(level: str, message: str):
        logger.info(message)
        if log_callback:
            await log_callback(level, message)

    # 找出需要获取详情的 PubMed 文献（无摘要的）
    pubmed_pmids = [a.source_id for a in articles if a.source == "pubmed" and not a.abstract]
    other_articles = [a for a in articles if not (a.source == "pubmed" and not a.abstract)]

    if not pubmed_pmids:
        await emit("info", "所有文献已有摘要，无需额外获取")
        return articles

    await emit("info", f"正在获取 {len(pubmed_pmids)} 篇 PubMed 文献的摘要...")

    source = PubMedSource(api_key=ncbi_api_key)
    detailed = await source.fetch_details(pubmed_pmids)

    # 建立 PMID → 详细 Article 的映射
    detail_map = {a.source_id: a for a in detailed}

    # 合并：用详情替换原始文献
    result = []
    for a in articles:
        if a.source == "pubmed" and not a.abstract and a.source_id in detail_map:
            result.append(detail_map[a.source_id])
        else:
            result.append(a)

    fetched_count = sum(1 for a in result if a.source_id in detail_map and a.abstract)
    await emit("success", f"已获取 {fetched_count} 篇文献的摘要")
    return result


def create_data_acquire_tool(
    ncbi_api_key: Optional[str] = None,
    patentsview_api_key: Optional[str] = None,
    uspto_api_key: Optional[str] = None,
    max_results: int = 20,
    enabled_sources: Optional[list[str]] = None,
):
    """创建 DataAcquireAgent 的 LangChain Tool"""

    @tool
    def search_literature(query: str) -> str:
        """搜索生物医药文献和专利。输入检索关键词，从启用的数据源（PubMed、bioRxiv、PatentsView、USPTO ODP）并行检索，返回去重后的结果列表（JSON 格式）。"""
        articles = asyncio.run(
            acquire_articles(
                query=query,
                max_results=max_results,
                ncbi_api_key=ncbi_api_key,
                patentsview_api_key=patentsview_api_key,
                uspto_api_key=uspto_api_key,
                enabled_sources=enabled_sources,
            )
        )
        return json.dumps(
            [a.model_dump(mode="json") for a in articles],
            ensure_ascii=False,
            indent=2,
        )

    return search_literature
