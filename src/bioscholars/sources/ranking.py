"""文献优先级：发表时间与期刊影响力

期刊影响力取自 OpenAlex 的公开指标（近两年篇均被引、h 指数），换算为 0-100 分。
它不是 JCR 影响因子（后者需付费授权），但高低次序大体一致。
"""

import json
import logging
import math
import time
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

import certifi
import httpx

from bioscholars.models.article import Article

logger = logging.getLogger(__name__)

SORT_BALANCED = "balanced"     # 综合：贴题程度 + 发表时间 + 期刊影响力
SORT_DATE = "date"             # 最新发表
SORT_IMPACT = "impact"         # 期刊影响力
SORT_RELEVANCE = "relevance"   # 与检索词的相关性
SORT_OPTIONS = (SORT_BALANCED, SORT_DATE, SORT_IMPACT, SORT_RELEVANCE)

_RECENCY_HALF_LIFE = 5.0   # 综合排序中，时间得分每过多少年减半
_CACHE_DAYS = 90
_BATCH = 100               # OpenAlex 单次最多查询的 ISSN 数

# 期刊指标: (近两年篇均被引, h 指数)
Metrics = tuple[float, int]


def impact_score(metrics: Optional[Metrics]) -> Optional[float]:
    """期刊影响力得分（0-100），近两年被引与长期积累各占一半"""
    if not metrics:
        return None
    citedness, h_index = metrics
    recent = min(1.0, math.log1p(max(citedness, 0)) / math.log1p(60))
    lasting = min(1.0, max(h_index, 0) / 1200) ** 0.5
    return round((recent + lasting) * 50, 1)


def priority(
    sort: str, pub_date: Optional[date], impact: Optional[float], topic: float = 0.5
) -> float:
    """按所选依据计算优先级，越大越靠前；topic 为贴题程度（0-1），仅用于综合排序"""
    ordinal = pub_date.toordinal() if pub_date else 0
    if sort == SORT_IMPACT:
        # 影响力相同时，新发表的在前
        return (impact or 0) + ordinal / 1e7
    if sort == SORT_BALANCED:
        recency = 0.0
        if pub_date:
            years = max((date.today() - pub_date).days, 0) / 365
            recency = 0.5 ** (years / _RECENCY_HALF_LIFE)
        return 0.4 * topic + 0.3 * recency + 0.3 * (impact or 0) / 100
    return ordinal


def sort_articles(articles: list[Article], sort: str) -> None:
    """按所选依据排列文献（原地）；按相关性时保持数据源返回的次序"""
    if sort != SORT_RELEVANCE:
        articles.sort(key=lambda a: priority(
            sort, a.pub_date, a.journal_impact,
            0.5 if a.topic_score is None else a.topic_score / 100,
        ), reverse=True)


class JournalMetrics:
    """期刊指标查询，结果缓存在本地文件"""

    def __init__(self, cache_file: Optional[Path] = None):
        self._file = cache_file
        self._data: dict[str, dict] = {}   # ISSN → {"m": [被引, h] 或 None, "t": 查询时间}
        if cache_file and cache_file.exists():
            try:
                self._data = json.loads(cache_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                logger.warning("读取期刊指标缓存失败: %s", e)

    async def lookup(self, issns: Iterable[str]) -> tuple[dict[str, Metrics], bool]:
        """查询期刊指标，返回 (ISSN → 指标, 是否全部查询成功)"""
        wanted = {i for i in issns if i}
        expired = time.time() - _CACHE_DAYS * 86400
        missing = sorted(i for i in wanted if self._data.get(i, {}).get("t", 0) < expired)
        ok = True
        if missing:
            try:
                async with httpx.AsyncClient(timeout=20, verify=certifi.where()) as client:
                    for i in range(0, len(missing), _BATCH):
                        await self._fetch(client, missing[i:i + _BATCH])
            except Exception as e:
                logger.warning("获取期刊指标失败: %s", e)
                ok = False
            self._save()
        found = {}
        for issn in wanted:
            metrics = self._data.get(issn, {}).get("m")
            if metrics:
                found[issn] = (metrics[0], metrics[1])
        return found, ok

    async def _fetch(self, client: httpx.AsyncClient, issns: list[str]) -> None:
        resp = await client.get("https://api.openalex.org/sources", params={
            "filter": "issn:" + "|".join(issns),
            "per-page": str(_BATCH),
            "select": "issn,summary_stats",
        })
        resp.raise_for_status()
        now = time.time()
        best: dict[str, list] = {}
        for item in resp.json().get("results", []):
            stats = item.get("summary_stats") or {}
            metrics = [stats.get("2yr_mean_citedness") or 0, stats.get("h_index") or 0]
            for issn in item.get("issn") or []:
                # 少数 ISSN 对应多条记录，取 h 指数较高的
                if issn not in best or metrics[1] > best[issn][1]:
                    best[issn] = metrics
        # 查不到的也记下来，避免反复查询
        for issn in {*issns, *best}:
            self._data[issn] = {"m": best.get(issn), "t": now}

    def _save(self) -> None:
        if not self._file:
            return
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._file.write_text(json.dumps(self._data), encoding="utf-8")
        except OSError as e:
            logger.warning("保存期刊指标缓存失败: %s", e)
