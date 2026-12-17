"""PMC 全文下载服务

通过 NCBI PMC 开放获取服务下载文献全文 PDF。
流程: PMID → PMCID → OA PDF URL → 下载
"""

import logging
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

import certifi
import httpx

logger = logging.getLogger(__name__)

ELINK_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/elink.fcgi"
OA_SERVICE_URL = "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi"


async def pmid_to_pmcid(
    pmid: str,
    api_key: Optional[str] = None,
) -> Optional[str]:
    """通过 Entrez elink 将 PMID 转换为 PMCID，无对应则返回 None"""
    params: dict = {
        "dbfrom": "pubmed",
        "db": "pmc",
        "id": pmid,
        "retmode": "json",
        "tool": "bioscholars",
    }
    if api_key:
        params["api_key"] = api_key

    try:
        async with httpx.AsyncClient(timeout=30, verify=certifi.where(), follow_redirects=True) as client:
            resp = await client.get(ELINK_URL, params=params)
            resp.raise_for_status()
            data = resp.json()

        for linkset in data.get("linksets", []):
            for linksetdb in linkset.get("linksetdbs", []):
                if linksetdb.get("linkname") == "pubmed_pmc":
                    links = linksetdb.get("links", [])
                    if links:
                        pmcid = f"PMC{links[0]}"
                        logger.info("PMID %s → %s", pmid, pmcid)
                        return pmcid

        logger.info("PMID %s 不在 PMC 中", pmid)
        return None
    except Exception as e:
        logger.error("PMID→PMCID 转换失败 (%s): %s", pmid, e)
        return None


async def get_oa_pdf_url(pmcid: str) -> Optional[str]:
    """查询 PMC OA 服务，获取开放获取 PDF 下载链接"""
    params = {"id": pmcid}

    try:
        async with httpx.AsyncClient(timeout=30, verify=certifi.where(), follow_redirects=True) as client:
            resp = await client.get(OA_SERVICE_URL, params=params)
            resp.raise_for_status()

        # 解析 XML 响应：<OA><records><record><link format="pdf" href="ftp://..."/>
        root = ET.fromstring(resp.text)

        for record in root.findall(".//record"):
            for link in record.findall("link"):
                if link.get("format") == "pdf":
                    href = link.get("href", "")
                    # OA 服务返回 ftp:// URL，转为 https://
                    if href.startswith("ftp://ftp.ncbi.nlm.nih.gov/"):
                        href = href.replace("ftp://ftp.ncbi.nlm.nih.gov/", "https://ftp.ncbi.nlm.nih.gov/", 1)
                    logger.info("%s OA PDF: %s", pmcid, href)
                    return href

        logger.info("%s 无开放获取 PDF", pmcid)
        return None
    except Exception as e:
        logger.error("查询 OA 状态失败 (%s): %s", pmcid, e)
        return None


async def download_pdf(
    url: str,
    save_path: Path,
) -> Path:
    """下载 PDF 文件到本地"""
    save_path.parent.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=120, follow_redirects=True, verify=certifi.where()) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        # 有些“PDF 链接”实际返回网页，避免把网页存成 .pdf
        if b"%PDF" not in resp.content[:1024]:
            raise ValueError("该链接返回的不是 PDF 文件")
        save_path.write_bytes(resp.content)

    logger.info("PDF 已下载: %s (%d KB)", save_path.name, len(resp.content) // 1024)
    return save_path


async def download_pubmed_pdf(
    pmid: str,
    download_dir: Path,
    api_key: Optional[str] = None,
) -> Optional[Path]:
    """完整的 PubMed 文献 PDF 下载流程

    Returns:
        PDF 文件路径，或 None（无法下载）
    """
    # 检查本地缓存
    pdf_path = download_dir / f"pubmed_{pmid}.pdf"
    if pdf_path.exists():
        logger.info("本地已有: %s", pdf_path.name)
        return pdf_path

    # Step 1: PMID → PMCID
    pmcid = await pmid_to_pmcid(pmid, api_key)
    if not pmcid:
        return None

    # Step 2: 获取 OA PDF URL
    pdf_url = await get_oa_pdf_url(pmcid)
    if not pdf_url:
        return None

    # Step 3: 下载 PDF
    return await download_pdf(pdf_url, pdf_path)


async def download_biorxiv_pdf(
    doi: str,
    download_dir: Path,
) -> Optional[Path]:
    """下载 bioRxiv 预印本 PDF

    bioRxiv 文章通过 DOI 构造 PDF URL。
    """
    if not doi:
        return None

    # 文件名：将 DOI 中的 / 替换为 _
    safe_name = doi.replace("/", "_")
    pdf_path = download_dir / f"biorxiv_{safe_name}.pdf"
    if pdf_path.exists():
        logger.info("本地已有: %s", pdf_path.name)
        return pdf_path

    # 不带版本号，bioRxiv 会 302 重定向到最新版本
    pdf_url = f"https://www.biorxiv.org/content/{doi}.full.pdf"

    try:
        return await download_pdf(pdf_url, pdf_path)
    except Exception as e:
        logger.error("bioRxiv PDF 下载失败 (%s): %s", doi, e)
        return None
