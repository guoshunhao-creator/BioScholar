"""全网 PDF 全文搜索

当 PMC OA 下载失败时，通过 Semantic Scholar API（基于 DOI 或 PMID）查询开放获取 PDF。
"""

import logging
from dataclasses import dataclass
from typing import Optional, Callable, Awaitable

import certifi
import httpx

logger = logging.getLogger(__name__)

API_TIMEOUT = 20

LogCallback = Callable[[str, str], Awaitable[None]]


@dataclass
class PdfSearchResult:
    """PDF 搜索结果"""
    pdf_url: str
    found_via: str  # 目前为 "semantic_scholar"


async def _noop_log(level: str, message: str) -> None:
    pass


async def search_semantic_scholar(
    doi: Optional[str] = None,
    pmid: Optional[str] = None,
    log: LogCallback = _noop_log,
) -> Optional[PdfSearchResult]:
    """通过 Semantic Scholar API 搜索 OA PDF"""
    if doi:
        paper_id = f"DOI:{doi}"
    elif pmid:
        paper_id = f"PMID:{pmid}"
    else:
        await log("warning", "[Semantic Scholar] 缺少 DOI 和 PMID，跳过")
        return None

    url = f"https://api.semanticscholar.org/graph/v1/paper/{paper_id}"
    params = {"fields": "openAccessPdf"}

    await log("info", f"[Semantic Scholar] 正在查询: {paper_id}")

    try:
        async with httpx.AsyncClient(
            timeout=API_TIMEOUT,
            verify=certifi.where(),
            follow_redirects=True,
        ) as client:
            resp = await client.get(url, params=params)

            if resp.status_code == 404:
                await log("info", "[Semantic Scholar] 未找到该文献")
                return None

            if resp.status_code == 429:
                await log("warning", "[Semantic Scholar] 达到速率限制，请稍后重试")
                return None

            resp.raise_for_status()
            data = resp.json()

        oa_pdf = data.get("openAccessPdf") or {}
        pdf_url = oa_pdf.get("url")

        if pdf_url:
            await log("success", f"[Semantic Scholar] 找到 PDF")
            return PdfSearchResult(pdf_url=pdf_url, found_via="semantic_scholar")

        await log("info", "[Semantic Scholar] 该文献无开放获取 PDF")
        return None

    except httpx.TimeoutException:
        await log("warning", "[Semantic Scholar] 请求超时")
        return None
    except Exception as e:
        await log("warning", f"[Semantic Scholar] 查询失败: {e}")
        return None


async def search_pdf_fulltext(
    doi: Optional[str] = None,
    pmid: Optional[str] = None,
    log: LogCallback = _noop_log,
) -> Optional[PdfSearchResult]:
    """全网搜索 PDF 全文（主入口）

    目前只查询 Semantic Scholar。
    """
    if not doi and not pmid:
        await log("error", "搜索全文需要 DOI 或 PMID")
        return None

    await log("info", f"开始搜索全文 (DOI={doi or '无'}, PMID={pmid or '无'})")

    result = await search_semantic_scholar(doi=doi, pmid=pmid, log=log)
    if result:
        return result

    await log("warning", "未找到可用的 PDF 全文")
    return None
