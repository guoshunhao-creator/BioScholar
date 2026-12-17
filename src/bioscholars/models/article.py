"""文献数据模型"""

import re
from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class AuthorDetail(BaseModel):
    """作者的详细信息"""

    name: str
    affiliation_ids: list[int] = Field(
        default_factory=list, description="所属单位在 Article.affiliations 中的序号（从 0 开始）"
    )
    orcid: Optional[str] = None
    email: Optional[str] = Field(default=None, description="论文中公开的联系邮箱，通常为通讯作者")


_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def build_author_details(
    raw_authors: list[tuple[str, list[str], Optional[str]]],
) -> tuple[list[str], list[AuthorDetail]]:
    """整理作者信息，返回 (去重后的单位列表, 作者详情)

    Args:
        raw_authors: 每位作者的 (姓名, 单位原文列表, ORCID)。单位原文中常夹带邮箱，会提取出来
    """
    affiliations: list[str] = []
    index: dict[str, int] = {}
    details: list[AuthorDetail] = []
    for name, raw_affiliations, orcid in raw_authors:
        email = None
        ids: list[int] = []
        for raw in raw_affiliations:
            found = _EMAIL_RE.search(raw or "")
            if found:
                email = email or found.group(0).rstrip(".")
            text = _EMAIL_RE.sub("", raw or "")
            text = re.sub(r"https?://\S+", "", text)
            text = re.sub(r"(?:Electronic address|E-?mail(?: address)?)\s*:?(?=[\s;,.]*(?:$|;))", "", text, flags=re.IGNORECASE)
            # 有些期刊把多个单位用分号写在一起，拆开后才能正确去重
            for part in text.split(";"):
                part = re.sub(r"\s+", " ", part).strip(" ,.:")
                part = re.sub(r"^and\b\s*", "", part)
                if len(part) < 3:
                    continue
                key = part.lower()
                if key not in index:
                    index[key] = len(affiliations)
                    affiliations.append(part)
                if index[key] not in ids:
                    ids.append(index[key])
        orcid_match = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dXx]", orcid or "")
        details.append(AuthorDetail(
            name=name,
            affiliation_ids=ids,
            orcid=orcid_match.group(0).upper() if orcid_match else None,
            email=email,
        ))
    return affiliations, details


class Article(BaseModel):
    """标准化的文献数据模型，作为所有数据源的统一输出格式"""

    source: str = Field(description="数据来源: pubmed / biorxiv / patentsview / uspto_odp")
    source_id: str = Field(description="来源平台的原始 ID（PMID / bioRxiv ID）")
    title: str = Field(description="文献标题")
    authors: list[str] = Field(default_factory=list, description="作者列表")
    affiliations: list[str] = Field(default_factory=list, description="作者单位列表（去重）")
    author_details: list[AuthorDetail] = Field(default_factory=list, description="作者详情（单位、ORCID、邮箱）")
    abstract: str = Field(default="", description="摘要")
    journal: str = Field(default="", description="期刊名")
    issn: Optional[str] = Field(default=None, description="期刊 ISSN")
    topic_score: Optional[int] = Field(default=None, description="对最近一次检索的贴题程度（0-100，见 sources/topic.py）")
    journal_impact: Optional[float] = Field(default=None, description="期刊影响力得分（0-100，见 sources/ranking.py）")
    journal_citedness: Optional[float] = Field(default=None, description="期刊近两年篇均被引")
    journal_h_index: Optional[int] = Field(default=None, description="期刊 h 指数")
    pub_date: Optional[date] = Field(default=None, description="发表日期")
    doi: Optional[str] = Field(default=None, description="DOI")
    url: str = Field(default="", description="全文链接")
    keywords: list[str] = Field(default_factory=list, description="关键词列表")
    patent_number: Optional[str] = Field(default=None, description="专利号（仅专利数据源）")

    def brief(self) -> str:
        """返回文献的简要描述，用于 LLM 输入"""
        date_str = self.pub_date.isoformat() if self.pub_date else "N/A"
        authors_str = ", ".join(self.authors[:3])
        if len(self.authors) > 3:
            authors_str += " et al."
        return (
            f"Title: {self.title}\n"
            f"Authors: {authors_str}\n"
            f"Journal: {self.journal} | Date: {date_str}\n"
            f"DOI: {self.doi or 'N/A'}\n"
            f"Abstract: {self.abstract}\n"
        )
