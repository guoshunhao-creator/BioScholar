"""AnalysisAgent - 分析综述 Agent

基于检索到的文献列表，使用 LLM 生成结构化的分析综述报告。
文献数量较多时采用 Map-Reduce 策略：分批摘要 → 综合综述。
封装为 LangChain Tool 供 OrchestratorAgent 调用。
"""

import json
import logging
from typing import Awaitable, Callable

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

MAX_INPUT_TOKENS = 15000   # 一次输入的文献内容上限（缺省值，配置项 llm.max_input_tokens）
CHARS_PER_TOKEN = 4        # 英文约 4 个字符折合 1 个 token
MIN_ABSTRACT_CHARS = 200   # 文献极多时，每篇摘要至少保留的字符数
BATCH_SIZE = 25            # 每批文献数量

# 最终综述的 system prompt
SYSTEM_PROMPT = """你是一位资深的生物医药领域研究分析师。
你的任务是基于提供的文献列表（包含标题和摘要），撰写一份专业的综述分析报告。

报告要求：
1. **研究现状概述**：总结该领域当前的研究状况和主要方向
2. **关键发现**：提炼文献中最重要的发现和结论
3. **技术路线对比**：如果存在不同的技术路线或方法，进行对比分析
4. **研究趋势**：分析该领域的发展趋势和未来方向
5. **局限性说明**：指出当前研究的主要局限性

注意事项：
- 综述报告的最后要列出所包含的所有文献列表
- 所有结论必须基于提供的文献内容，不要编造信息
- 当需要输出表格式的对比时，为了避免表格格式未成功对齐导致混乱，可以采用列表的方式分别列出不同主体的各项内容
- 使用专业但易懂的语言
- 使用中文撰写
- 如果文献数量较少，如实说明分析的局限性
"""

# Map 阶段：分批摘要的 system prompt
MAP_SYSTEM_PROMPT = """你是一位生物医药领域研究分析师。
请阅读以下一批文献的标题和摘要，提取并总结关键信息。

请输出：
1. 这批文献涉及的主要研究主题和方向
2. 最重要的发现和结论（逐条列出）
3. 涉及的关键技术和方法
4. 值得关注的趋势

要求：
- 紧扣文献内容，不要编造
- 每条结论后标注来源文献的编号，如 [3]，编号须与给出的文献一致
- 使用中文
- 简明扼要，突出重点，控制在 800 字以内
"""

def create_analysis_tool(llm: BaseChatModel, max_input_tokens: int = MAX_INPUT_TOKENS):
    """创建 AnalysisAgent 的 LangChain Tool"""

    @tool
    def analyze_literature(articles_json: str) -> str:
        """分析文献列表并生成综述报告。输入为 JSON 格式的文献列表，输出为结构化的中文综述报告。"""
        try:
            articles = json.loads(articles_json)
        except json.JSONDecodeError:
            return "错误：无法解析文献列表 JSON"

        if not articles:
            return "未找到相关文献，无法生成综述。"

        # 构建文献摘要输入
        literature_text = _format_articles_for_llm(articles, max_input_tokens)

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"请基于以下 {len(articles)} 篇文献撰写综述分析报告：\n\n{literature_text}"),
        ]

        logger.info("AnalysisAgent: 正在基于 %d 篇文献生成综述...", len(articles))
        response = llm.invoke(messages)
        return response.content


    return analyze_literature


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：英文约 4 个字符 1 个，中文约 1 个字 1 个"""
    ascii_count = sum(1 for ch in text if ch.isascii())
    return ascii_count // CHARS_PER_TOKEN + len(text) - ascii_count + 1


def _abstract_limit(lengths: list[int], budget: int) -> int:
    """求每篇摘要的字符上限，使截断后的总长不超过 budget；短摘要省下的额度分给长摘要"""
    remaining = budget
    ordered = sorted(lengths)
    for i, length in enumerate(ordered):
        share = remaining // (len(ordered) - i)
        if length > share:
            return max(share, MIN_ABSTRACT_CHARS)
        remaining -= length
    return max(ordered, default=0)


def _shorten_abstract(text: str, limit: int) -> str:
    """超长时保留开头与结尾（结论通常在末尾），省略中间"""
    if len(text) <= limit:
        return text
    head = limit * 2 // 5
    return f"{text[:head]} ...（中间省略）... {text[-(limit - head):]}"


def _article_header(index: int, article: dict) -> str:
    authors = article.get("authors", [])
    authors_str = ", ".join(authors[:3])
    if len(authors) > 3:
        authors_str += " et al."
    return (
        f"[{index}] {article.get('title', 'N/A')}\n"
        f"    作者: {authors_str}\n"
        f"    期刊: {article.get('journal', 'N/A')} | 日期: {article.get('pub_date', 'N/A')}\n"
    )


def _format_articles_for_llm(
    articles: list[dict],
    max_input_tokens: int = MAX_INPUT_TOKENS,
    start_index: int = 1,
) -> str:
    """将文献列表格式化为 LLM 可读的文本，从 start_index 开始编号

    总量在 max_input_tokens 以内时摘要全文保留，超出时才按额度缩短较长的摘要。
    """
    entries = [
        (_article_header(i, article), article.get("abstract") or "N/A")
        for i, article in enumerate(articles, start_index)
    ]
    # 每篇另留 10 个 token 给“摘要:”等固定文字
    used = sum(estimate_tokens(header) + 10 for header, _ in entries)
    budget = max(max_input_tokens - used, 0) * CHARS_PER_TOKEN
    limit = _abstract_limit([len(abstract) for _, abstract in entries], budget)
    return "\n".join(
        f"{header}    摘要: {_shorten_abstract(abstract, limit)}\n"
        for header, abstract in entries
    )


def count_fitting(articles: list[dict], max_input_tokens: int) -> int:
    """即使把摘要压到最短，额度内最多能放下前多少篇（至少 1 篇）"""
    used = 0
    for i, article in enumerate(articles):
        abstract_len = min(len(article.get("abstract") or ""), MIN_ABSTRACT_CHARS)
        used += estimate_tokens(_article_header(i + 1, article)) + 20 + abstract_len // CHARS_PER_TOKEN
        if used > max_input_tokens:
            return max(i, 1)
    return len(articles)


def split_batches(articles: list[dict], max_input_tokens: int) -> list[list[dict]]:
    """按输入上限分批（每批最多 BATCH_SIZE 篇），尽量让摘要全文放得下"""
    batches: list[list[dict]] = []
    used = 0
    for i, article in enumerate(articles):
        cost = (
            estimate_tokens(_article_header(i + 1, article)) + 10
            + estimate_tokens(article.get("abstract") or "")
        )
        if not batches or used + cost > max_input_tokens or len(batches[-1]) >= BATCH_SIZE:
            batches.append([])
            used = 0
        batches[-1].append(article)
        used += cost
    return batches


def _group_summaries(summaries: list[str], max_input_tokens: int) -> list[list[str]]:
    """将分批摘要按输入上限分组；每组至少 2 份，保证逐轮合并后数量减少"""
    groups: list[list[str]] = []
    used = 0
    for summary in summaries:
        cost = estimate_tokens(summary) + 10
        if not groups or (used + cost > max_input_tokens and len(groups[-1]) >= 2):
            groups.append([])
            used = 0
        groups[-1].append(summary)
        used += cost
    return groups


def format_reference_list(articles: list[dict]) -> str:
    """生成文献列表（由程序拼接，保证与编号一致、不遗漏）"""
    lines = []
    for i, a in enumerate(articles, 1):
        authors = a.get("authors", [])
        who = (authors[0] + (" et al." if len(authors) > 1 else "")) if authors else ""
        year = str(a.get("pub_date") or "")[:4]
        info = ", ".join(x for x in (who, a.get("journal", ""), year) if x)
        link = f"https://doi.org/{a['doi']}" if a.get("doi") else a.get("url", "")
        lines.append(f"{i}. {a.get('title', 'N/A')} {info} {link}".rstrip())
    return "## 文献列表\n\n" + "\n".join(lines)


async def generate_review(
    articles: list[dict],
    invoke: Callable[[str, str], Awaitable[str]],
    log: Callable[[str, str], Awaitable[None]],
    user_prompt: str,
    extra_instructions: str = "",
    max_input_tokens: int = MAX_INPUT_TOKENS,
) -> str:
    """生成综述：一次放得下就直接写，放不下则分批摘要后再综合

    Args:
        invoke: 调用 LLM，签名为 async (system, user) -> str
        log: 日志回调，签名为 async (level, message)
        user_prompt: 用户可配置的报告要求
        extra_instructions: 附加要求（语言、侧重方向）
    """
    total = len(articles)
    role = "你是一位资深的生物医药领域研究分析师。\n"
    tail = (
        "\n\n引用文献时使用给出的编号，如 [3]。"
        "报告末尾的文献列表由系统自动附上，你不要再列出。" + extra_instructions
    )
    batches = split_batches(articles, max_input_tokens)

    if len(batches) == 1:
        await log("info", f"开始生成综述，共 {total} 篇文献")
        report = await invoke(
            f"{role}你的任务是基于提供的文献列表（包含标题和摘要），撰写一份专业的综述分析报告。\n\n{user_prompt}{tail}",
            f"请基于以下 {total} 篇文献撰写综述分析报告：\n\n"
            + _format_articles_for_llm(articles, max_input_tokens),
        )
        return f"{report.strip()}\n\n{format_reference_list(articles)}"

    await log("info", f"共 {total} 篇文献，将分 {len(batches)} 批处理（受模型单次输入上限限制）")
    summaries: list[str] = []
    start = 1
    for n, batch in enumerate(batches, 1):
        end = start + len(batch) - 1
        await log("info", f"[分批 {n}/{len(batches)}] 正在分析第 {start}-{end} 篇...")
        summaries.append(await invoke(
            MAP_SYSTEM_PROMPT + extra_instructions,
            f"以下是第 {n} 批（共 {len(batch)} 篇）文献：\n\n"
            + _format_articles_for_llm(batch, max_input_tokens, start_index=start),
        ))
        await log("success", f"[分批 {n}/{len(batches)}] 完成")
        start = end + 1

    # 分批摘要一次放不下时，先逐组合并
    groups = _group_summaries(summaries, max_input_tokens)
    while len(groups) > 1:
        await log("info", f"[合并] 分批摘要较多，先合并为 {len(groups)} 份...")
        summaries = [
            await invoke(
                MAP_SYSTEM_PROMPT + "\n本次输入是若干份分批摘要，请合并去重，保留文献编号。" + extra_instructions,
                "\n\n".join(group),
            ) if len(group) > 1 else group[0]
            for group in groups
        ]
        groups = _group_summaries(summaries, max_input_tokens)

    await log("info", "[综合] 正在生成最终综述...")
    combined = "\n\n".join(f"--- 第 {i} 份摘要 ---\n{s}" for i, s in enumerate(summaries, 1))
    report = await invoke(
        f"{role}你将收到对多批文献的分批摘要。请基于这些摘要，综合撰写一份完整的综述分析报告。\n\n{user_prompt}{tail}",
        f"以下是对 {total} 篇文献的分批摘要，请综合撰写最终综述：\n\n{combined}",
    )
    return f"{report.strip()}\n\n{format_reference_list(articles)}"
