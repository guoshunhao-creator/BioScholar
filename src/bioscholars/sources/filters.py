"""检索筛选条件：转换为各数据源的检索语法

同类条件之间为“或”（如两个期刊，满足任一即可），不同类条件之间为“且”；
“包含关键词”例外，每个都必须满足。
"""

import re
from typing import Literal

from pydantic import BaseModel

FilterField = Literal[
    "journal", "author", "affiliation", "type", "title", "keyword", "exclude", "free",
]


class SearchFilter(BaseModel):
    """一条筛选条件（发表时间另由 date_from / date_to 表示）"""
    field: FilterField
    value: str


# 文献类型 → PubMed 的 Publication Type
ARTICLE_TYPES = {
    "review": "Review",
    "systematic_review": "Systematic Review",
    "meta_analysis": "Meta-Analysis",
    "clinical_trial": "Clinical Trial",
    "rct": "Randomized Controlled Trial",
    "guideline": "Practice Guideline",
    "case_report": "Case Reports",
}

# PubMed 不认识的常用期刊简称
_JOURNAL_ALIASES = {
    "nejm": "N Engl J Med",
    "pnas": "Proc Natl Acad Sci U S A",
    "jco": "J Clin Oncol",
    "jacs": "J Am Chem Soc",
    "sttt": "Signal Transduct Target Ther",
    "nc": "Nat Commun",
    "nar": "Nucleic Acids Res",
    "jem": "J Exp Med",
    "jci": "J Clin Invest",
}

FIELD_LABELS = {
    "journal": "期刊", "author": "作者", "affiliation": "单位", "type": "文献类型",
    "title": "标题包含", "keyword": "标题或摘要包含", "exclude": "排除", "free": "免费全文",
}
_TYPE_LABELS = {
    "review": "综述", "systematic_review": "系统综述", "meta_analysis": "荟萃分析",
    "clinical_trial": "临床试验", "rct": "随机对照试验", "guideline": "指南", "case_report": "病例报告",
}


def clean_value(value: str) -> str:
    """去掉会破坏检索语法的字符"""
    return re.sub(r'["\[\]()|!\\]+', " ", value).strip()


def values_of(filters: list[SearchFilter], field: str) -> list[str]:
    """取某一类条件的全部取值（去重、去空）"""
    values = (clean_value(f.value) for f in filters if f.field == field)
    return list(dict.fromkeys(v for v in values if v))


def author_variants(name: str) -> list[str]:
    """作者姓名的两种次序：PubMed 用“姓 名”，而用户常按“名 姓”输入"""
    words = name.replace(",", " ").split()
    if len(words) < 2:
        return words
    variants = [
        " ".join(words),
        " ".join([words[-1], *words[:-1]]),   # 名 姓 → 姓 名
        " ".join([*words[1:], words[0]]),     # 姓 名 → 名 姓
    ]
    return list(dict.fromkeys(variants))


def to_pubmed(filters: list[SearchFilter]) -> str:
    """转换为追加在 PubMed 检索式之后的条件"""
    def any_of(values: list[str], tag: str) -> str:
        return "(" + " OR ".join(f'"{v}"[{tag}]' for v in values) + ")"

    parts: list[str] = []
    # 去掉开头的 The：PubMed 登记的是 “Lancet” 而不是 “The Lancet”
    journals = [re.sub(r"^the\s+", "", v, flags=re.I) for v in values_of(filters, "journal")]
    journals = [_JOURNAL_ALIASES.get(v.lower(), v) for v in journals]
    if journals:
        parts.append(any_of(journals, "Journal"))
    authors = [x for v in values_of(filters, "author") for x in author_variants(v)]
    if authors:
        parts.append(any_of(authors, "Author"))
    if affiliations := values_of(filters, "affiliation"):
        parts.append(any_of(affiliations, "Affiliation"))
    types = [ARTICLE_TYPES[v] for v in values_of(filters, "type") if v in ARTICLE_TYPES]
    if types:
        parts.append(any_of(types, "Publication Type"))
    parts += [f'"{v}"[Title]' for v in values_of(filters, "title")]
    parts += [f'"{v}"[Title/Abstract]' for v in values_of(filters, "keyword")]
    if any(f.field == "free" for f in filters):
        parts.append('"free full text"[Filter]')
    clause = "".join(f" AND {p}" for p in parts)
    return clause + "".join(f' NOT "{v}"[Title/Abstract]' for v in values_of(filters, "exclude"))


def loosen_journals(clause: str, unknown: list[str]) -> str:
    """把 PubMed 不认识的期刊全称去掉引号，让它自行识别常用写法

    带引号时只认登记的全称（如 “Lancet Oncology” 登记为 “The Lancet. Oncology”）；
    不带引号又会把 “Nature” 等扩大到其他期刊，所以只对不认识的名称放宽。
    """
    for phrase in unknown:
        if phrase.endswith("[Journal]"):
            # 转为小写，避免名称中的 AND / OR 被当作运算符
            clause = clause.replace(phrase, phrase.replace('"', "").lower().replace("[journal]", "[Journal]"))
    return clause


def to_openalex(filters: list[SearchFilter]) -> list[str]:
    """转换为 OpenAlex 的 filter 条件"""
    def quoted(values: list[str]) -> str:
        # 逗号、冒号是 filter 的语法字符
        words = [f'"{re.sub(r"[,:*?]+", " ", v).strip()}"' for v in values]
        return words[0] if len(words) == 1 else "(" + " OR ".join(words) + ")"

    parts: list[str] = []
    authors = [x for v in values_of(filters, "author") for x in author_variants(v)]
    if authors:
        parts.append(f"raw_author_name.search:{quoted(authors)}")
    if affiliations := values_of(filters, "affiliation"):
        parts.append(f"raw_affiliation_strings.search:{quoted(affiliations)}")
    parts += [f"title.search:{quoted([v])}" for v in values_of(filters, "title")]
    parts += [f"title_and_abstract.search:{quoted([v])}" for v in values_of(filters, "keyword")]
    parts += [f"title_and_abstract.search:!{quoted([v])}" for v in values_of(filters, "exclude")]
    return parts


def to_epmc(filters: list[SearchFilter]) -> str:
    """转换为追加在 Europe PMC 检索式之后的条件"""
    def any_of(values: list[str], tag: str) -> str:
        return "(" + " OR ".join(f'{tag}:"{v}"' for v in values) + ")"

    parts: list[str] = []
    authors = [x for v in values_of(filters, "author") for x in author_variants(v)]
    if authors:
        parts.append(any_of(authors, "AUTH"))
    if affiliations := values_of(filters, "affiliation"):
        parts.append(any_of(affiliations, "AFF"))
    parts += [f'TITLE:"{v}"' for v in values_of(filters, "title")]
    parts += [f'TITLE_ABS:"{v}"' for v in values_of(filters, "keyword")]
    clause = "".join(f" AND {p}" for p in parts)
    return clause + "".join(f' NOT TITLE_ABS:"{v}"' for v in values_of(filters, "exclude"))


def preprint_conflict(filters: list[SearchFilter]) -> str:
    """预印本不可能满足的条件，返回原因；没有冲突时返回空串"""
    journals = values_of(filters, "journal")
    if journals and not any("biorxiv" in j.lower() for j in journals):
        return "预印本不属于所选期刊"
    if values_of(filters, "type"):
        return "预印本没有文献类型信息"
    return ""


def describe(filters: list[SearchFilter], date_from: str = "", date_to: str = "") -> str:
    """筛选条件的文字说明，用于日志"""
    parts = []
    if date_from or date_to:
        parts.append(f"发表时间 {date_from or '不限'} 至 {date_to or '今天'}")
    for field, label in FIELD_LABELS.items():
        if field == "free":
            if any(f.field == "free" for f in filters):
                parts.append("只看免费全文")
        elif values := values_of(filters, field):
            names = [_TYPE_LABELS.get(v, v) for v in values] if field == "type" else values
            parts.append(f"{label}: {'、'.join(names)}")
    return "；".join(parts)
