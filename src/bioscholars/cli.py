"""BioScholar CLI 入口"""

import asyncio
import os
import logging
import sys
from typing import Optional

# 修复 conda 环境下 SSL_CERT_FILE 指向不存在文件的问题
if os.environ.get("SSL_CERT_FILE") and not os.path.exists(os.environ["SSL_CERT_FILE"]):
    import certifi
    os.environ["SSL_CERT_FILE"] = certifi.where()

import click

from bioscholars.config import load_config, create_llm, get_data_dir, resolve_llm_api_key


def setup_logging(verbose: bool = False):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@click.group()
@click.version_option(version="0.1.0", prog_name="bioscholars")
def main():
    """BioScholar: 链接生物医药碎片化知识的智能中枢"""
    pass


@main.command()
@click.argument("query")
@click.option("--max-results", "-n", default=None, type=int, help="每个数据源的最大返回数")
@click.option("--date-from", default=None, help="起始日期 (YYYY-MM-DD)")
@click.option("--date-to", default=None, help="截止日期 (YYYY-MM-DD)")
@click.option("--output", "-o", default=None, help="输出到 Markdown 文件")
@click.option("--scope", type=click.Choice(["title", "title_abstract", "mesh", "all"]), default=None, help="检索范围: 标题 / 标题和摘要 / 加主题词 / 所有元数据")
@click.option("--sort", type=click.Choice(["balanced", "date", "impact", "relevance"]), default=None, help="优先获取: 综合 / 最新 / 期刊影响力 / 相关性")
@click.option("--ai", "use_ai", is_flag=True, help="先用大模型优化检索词（支持中文、自然语言）")
@click.option("--review", is_flag=True, help="检索后用大模型生成综述")
@click.option("--llm", default=None, help="LLM provider (openai / anthropic)")
@click.option("--model", default=None, help="LLM 模型名称")
@click.option("--verbose", "-v", is_flag=True, help="详细日志输出")
def search(
    query: str,
    max_results: Optional[int],
    date_from: Optional[str],
    date_to: Optional[str],
    output: Optional[str],
    scope: Optional[str],
    sort: Optional[str],
    use_ai: bool,
    review: bool,
    llm: Optional[str],
    model: Optional[str],
    verbose: bool,
):
    """检索生物医药文献（默认不调用大模型）

    示例: bioscholars search "PD-L1 ADC drug resistance"
    """
    setup_logging(verbose)

    # 加载配置
    config = load_config()

    # CLI 参数覆盖配置文件
    if max_results is not None:
        config.search.max_results = max_results
    if scope:
        config.search.scope = scope
    if sort:
        config.search.sort = sort
    if llm:
        config.llm.provider = llm
    if model:
        config.llm.model = model

    # 只有使用 --ai 或 --review 时才需要大模型
    llm_instance = None
    if use_ai or review:
        try:
            llm_instance = create_llm(config)
        except Exception as e:
            click.echo(f"错误：大模型配置有误: {e}", err=True)
            sys.exit(1)

    async def log(level: str, message: str):
        click.echo(f"  {message}")

    click.echo(f"正在检索: {query}")
    try:
        articles, report = asyncio.run(
            _run_search(config, query, date_from, date_to, llm_instance, use_ai, review, log)
        )
    except Exception as e:
        click.echo(f"执行失败: {e}", err=True)
        sys.exit(1)

    if review and report:
        output_text = report
    else:
        output_text = "\n\n".join(
            f"[{i}] {a.brief()}链接: {a.url}" for i, a in enumerate(articles, 1)
        ) or "未找到相关文献"

    click.echo("\n" + "=" * 60)
    click.echo(output_text)
    click.echo("=" * 60)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write("# BioScholar 检索结果\n\n")
            f.write(f"**查询**: {query}\n\n")
            f.write(output_text)
        click.echo(f"\n结果已保存到: {output}")


async def _run_search(config, query, date_from, date_to, llm, use_ai, review, log):
    """检索文献，按需生成综述；返回 (文献列表, 综述文本)"""
    from bioscholars.agents.analysis import generate_review
    from bioscholars.agents.data_acquire import acquire_articles
    from bioscholars.query_processor import (
        direct_query, get_query_for_source, has_chinese, preprocess_query,
    )

    if use_ai:
        processed = await preprocess_query(query, llm, log, timeout=config.llm.query_timeout)
    else:
        processed = direct_query(query)
        if has_chinese(query):
            await log("warning", "数据源均为英文，中文检索词可能找不到结果，可加 --ai 自动转换")

    articles = await acquire_articles(
        query=query,
        max_results=config.search.max_results,
        date_from=date_from or config.search.date_from or None,
        date_to=date_to or config.search.date_to or None,
        ncbi_api_key=config.ncbi_api_key,
        patentsview_api_key=config.patentsview_api_key,
        uspto_api_key=config.uspto_api_key,
        enabled_sources=config.search.sources,
        log_callback=log,
        sort=config.search.sort,
        scope=config.search.scope,
        metrics_file=get_data_dir(config) / "cache" / "journal_metrics.json",
        query_for_source=lambda name: get_query_for_source(processed, name),
    )
    if not review or not articles:
        return articles, ""

    async def invoke(system: str, user: str) -> str:
        response = await asyncio.to_thread(llm.invoke, [("system", system), ("human", user)])
        return response.content

    report = await generate_review(
        [a.model_dump(mode="json") for a in articles],
        invoke,
        log,
        user_prompt=config.output.analysis_prompt,
        max_input_tokens=config.llm.max_input_tokens,
    )
    return articles, report


@main.command("check-llm")
def check_llm():
    """测试 config/default.yaml 中的大模型配置能否连通"""
    config = load_config()
    click.echo(f"接口类型: {config.llm.provider}")
    click.echo(f"模型名称: {config.llm.model}")
    click.echo(f"接口地址: {config.llm.base_url or '官方默认'}")
    click.echo(f"API Key:  {'已配置' if resolve_llm_api_key(config) else '未配置'}")
    click.echo("正在发送测试消息...")
    try:
        response = create_llm(config).invoke("请只回复两个字：正常")
    except Exception as e:
        click.echo(f"连接失败: {e}", err=True)
        sys.exit(1)
    click.echo(f"连接成功，模型回复: {response.content}")


if __name__ == "__main__":
    main()
