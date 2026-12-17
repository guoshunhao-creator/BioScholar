"""查询预处理模块

默认直接使用用户输入的检索词（direct_query，不调用 LLM）；
用户主动选择“AI 检索”时，才用 LLM 将自然语言转换为各数据源优化的结构化搜索词。
Prompt 从 config/SKILLS.md 加载，修改后即时生效。
"""

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Optional, Callable, Awaitable

from pydantic import BaseModel

from bioscholars.config import PROJECT_ROOT
from bioscholars.sources.boolean_query import is_boolean

logger = logging.getLogger(__name__)

SKILLS_PATH = PROJECT_ROOT / "config" / "SKILLS.md"


class ProcessedQuery(BaseModel):
    """LLM 预处理后的结构化查询"""
    original: str
    pubmed: str
    keywords: list[str]
    patents: str
    is_preprocessed: bool = True


def load_skill_prompt(skill_name: str = "query_preprocess") -> str:
    """从 config/SKILLS.md 加载指定 skill 的 prompt

    按 '## ' 二级标题分段，返回匹配 skill_name 的段落内容。
    每次调用从磁盘读取，修改即时生效。
    """
    if not SKILLS_PATH.exists():
        logger.warning("SKILLS.md 不存在: %s", SKILLS_PATH)
        return ""

    text = SKILLS_PATH.read_text(encoding="utf-8")

    # 按 "## " 分段
    sections = re.split(r"^## ", text, flags=re.MULTILINE)
    for section in sections:
        lines = section.strip().split("\n", 1)
        if lines and lines[0].strip().lower() == skill_name:
            return lines[1].strip() if len(lines) > 1 else ""

    logger.warning("SKILLS.md 中未找到 skill: %s", skill_name)
    return ""


def _parse_llm_json(text: str) -> dict:
    """从 LLM 输出中解析 JSON，兼容 markdown 代码块包裹"""
    # 先尝试直接解析
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    # 提取 ```json ... ``` 或 ``` ... ``` 中的内容
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass

    # 提取第一个 { ... } 块
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    raise ValueError(f"无法从 LLM 输出中解析 JSON: {text[:200]}")


def fallback_query(raw_query: str) -> ProcessedQuery:
    """LLM 失败时的降级策略：用正则提取英文术语"""
    # 提取所有英文单词（含连字符和数字，如 PD-L1、CRISPR-Cas9、mRNA）
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9-]*", raw_query)
    # 过滤停用词和过短的词
    stopwords = {"the", "a", "an", "in", "of", "and", "or", "for", "to", "with", "on", "is", "are",
                 "was", "were", "be", "been", "what", "how", "which", "that", "this", "from", "about",
                 "study", "research", "recent", "latest", "new", "analysis", "review", "between"}
    keywords = [t for t in tokens if t.lower() not in stopwords and len(t) >= 2]

    if not keywords:
        # 纯中文且无英文术语，直接使用原始查询
        return ProcessedQuery(
            original=raw_query,
            pubmed=raw_query,
            keywords=[raw_query],
            patents=raw_query,
            is_preprocessed=False,
        )

    pubmed = " AND ".join(keywords)
    patents = " ".join(keywords)

    return ProcessedQuery(
        original=raw_query,
        pubmed=pubmed,
        keywords=keywords,
        patents=patents,
        is_preprocessed=False,
    )


def has_chinese(text: str) -> bool:
    return re.search(r"[\u4e00-\u9fff]", text) is not None


def direct_query(raw_query: str) -> ProcessedQuery:
    """不调用 LLM，直接使用用户输入的检索词

    英文输入原样交给 PubMed（支持 AND / OR、引号、[MeSH] 等语法）；
    含中文时只能提取其中的英文术语，因为各数据源均为英文。
    """
    if has_chinese(raw_query):
        return fallback_query(raw_query)

    # 其他数据源不识别 PubMed 的字段限定，去掉 [MeSH]、[Title] 等
    plain = re.sub(r"\[[^\]]*\]", " ", raw_query)
    terms = [
        (phrase or word).strip(" ,;")
        for phrase, word in re.findall(r'"([^"]+)"|([^\s"()]+)', plain)
    ]
    keywords = [t for t in terms if len(t) >= 2 and t.lower() not in ("and", "or", "not")]
    return ProcessedQuery(
        original=raw_query,
        pubmed=raw_query,
        keywords=keywords or [raw_query],
        patents=" ".join(keywords) or raw_query,
        is_preprocessed=False,
    )


async def preprocess_query(
    raw_query: str,
    llm,
    log_callback: Optional[Callable[[str, str], Awaitable[None]]] = None,
    timeout: float = 30.0,
) -> ProcessedQuery:
    """用 LLM 将自然语言查询转换为结构化搜索词

    Args:
        raw_query: 用户原始输入
        llm: LangChain ChatModel 实例
        log_callback: 可选的日志回调 async (level, message)
        timeout: LLM 调用超时（秒）

    Returns:
        ProcessedQuery 结构化查询对象
    """
    from langchain_core.messages import SystemMessage, HumanMessage

    async def log(level: str, msg: str):
        if log_callback:
            await log_callback(level, msg)

    # 加载 prompt
    prompt = load_skill_prompt("query_preprocess")
    if not prompt:
        await log("info", "未配置查询预处理 prompt，使用原始查询")
        return fallback_query(raw_query)

    try:
        await log("info", "正在分析查询意图...")

        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content=raw_query),
        ]

        response = await asyncio.wait_for(
            asyncio.to_thread(llm.invoke, messages),
            timeout=timeout,
        )

        data = _parse_llm_json(response.content)

        # 校验必要字段
        pubmed = data.get("pubmed", "")
        keywords = data.get("keywords", [])
        patents = data.get("patents", "")

        if not pubmed or not keywords:
            raise ValueError(f"LLM 返回缺少必要字段: pubmed={bool(pubmed)}, keywords={bool(keywords)}")

        result = ProcessedQuery(
            original=raw_query,
            pubmed=pubmed,
            keywords=keywords,
            patents=patents or " ".join(keywords),
            is_preprocessed=True,
        )

        await log("success", f"查询优化完成 → 关键词: {', '.join(keywords)}")
        logger.info("查询预处理成功: %s → pubmed=%s, keywords=%s", raw_query, pubmed, keywords)
        return result

    except asyncio.TimeoutError:
        await log("warning", f"查询分析超时（{timeout}s），使用降级策略")
        logger.warning("LLM 查询预处理超时: %s", raw_query)
    except Exception as e:
        await log("warning", f"查询分析失败: {e}，使用降级策略")
        logger.warning("LLM 查询预处理失败: %s, 错误: %s", raw_query, e)

    return fallback_query(raw_query)


def get_query_for_source(processed: ProcessedQuery, source_name: str) -> str:
    """根据数据源名称返回对应的查询字符串"""
    if source_name in ("pubmed", "top_journals"):
        return processed.pubmed
    elif source_name == "biorxiv":
        # 用户或大模型写的布尔检索式原样传递，由数据源自行解析；降级策略拼出的除外
        written = processed.is_preprocessed or processed.pubmed == processed.original
        if written and is_boolean(processed.pubmed):
            return processed.pubmed
        # 词组加引号，避免 "immune checkpoint" 被拆成两个词
        return " ".join(f'"{kw}"' if " " in kw.strip() else kw for kw in processed.keywords)
    elif source_name in ("patentsview", "uspto_odp"):
        return processed.patents
    else:
        return processed.original
