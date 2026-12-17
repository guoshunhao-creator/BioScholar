"""OrchestratorAgent - 顶层协调 Agent

接收用户查询，协调 DataAcquireAgent 和 AnalysisAgent 完成：
1. 分析查询意图，优化检索关键词
2. 调用 DataAcquireAgent 执行文献检索
3. 调用 AnalysisAgent 生成综述报告
4. 汇总输出最终结果
"""

import logging
from typing import Optional

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent

from bioscholars.agents.data_acquire import create_data_acquire_tool
from bioscholars.agents.analysis import MAX_INPUT_TOKENS, create_analysis_tool

logger = logging.getLogger(__name__)

ORCHESTRATOR_SYSTEM_PROMPT = """你是 BioScholar 的协调者 Agent，负责协调多个专业 Agent 完成生物医药文献检索与分析任务。

你有两个工具可用：
1. **search_literature**: 调用 DataAcquireAgent，从 PubMed、bioRxiv、PatentsView、USPTO ODP 检索文献和专利
2. **analyze_literature**: 调用 AnalysisAgent，基于文献列表生成综述报告

工作流程：
1. 分析用户的查询意图，提取核心检索关键词（英文，适合学术检索）
2. 调用 search_literature 工具执行检索
3. 将检索结果传给 analyze_literature 工具生成综述
4. 最终汇总文献列表和综述报告

注意事项：
- 检索关键词应使用英文，因为 PubMed 和 bioRxiv 是英文数据库
- 如果用户用中文提问，需要将关键词翻译为英文
- 综述报告使用中文输出
"""


def create_orchestrator(
    llm: BaseChatModel,
    ncbi_api_key: Optional[str] = None,
    patentsview_api_key: Optional[str] = None,
    uspto_api_key: Optional[str] = None,
    max_results: int = 20,
    enabled_sources: Optional[list[str]] = None,
    max_input_tokens: int = MAX_INPUT_TOKENS,
):
    """创建 OrchestratorAgent（基于 langgraph create_react_agent）"""

    # 创建下属 Agent 的 Tools
    search_tool = create_data_acquire_tool(
        ncbi_api_key=ncbi_api_key,
        patentsview_api_key=patentsview_api_key,
        uspto_api_key=uspto_api_key,
        max_results=max_results,
        enabled_sources=enabled_sources,
    )
    analysis_tool = create_analysis_tool(llm, max_input_tokens)

    tools = [search_tool, analysis_tool]

    # 创建 ReAct Agent
    agent = create_react_agent(
        model=llm,
        tools=tools,
        prompt=SystemMessage(content=ORCHESTRATOR_SYSTEM_PROMPT),
    )

    return agent
