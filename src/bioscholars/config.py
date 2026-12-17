"""配置管理

从 .env 和 config/default.yaml 加载配置。
"""

import json
import os
import re
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator


# 加载 .env
load_dotenv()

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class LLMConfig(BaseModel):
    provider: str = "openai"
    model: str = "gpt-4o"
    base_url: str = ""
    api_key: str = Field(default="", repr=False)  # 留空则读取 .env 中的 OPENAI_API_KEY / ANTHROPIC_API_KEY
    temperature: Optional[float] = 0.3   # 留空表示不传（部分推理模型不接受该参数）
    max_tokens: Optional[int] = None     # 单次回答的最大 token 数，留空用模型默认值
    timeout: float = 300                 # 单次调用超时（秒）
    query_timeout: float = 30            # 检索词优化的等待上限（秒），超时则直接用原始关键词检索
    max_input_tokens: int = 15000        # 一次输入给模型的文献内容上限（估算 token 数）
    max_retries: int = 6                 # 遇到限流（429）或临时故障时的重试次数，会按服务商要求的时间等待
    extra_body: dict = Field(default_factory=dict)  # 附加请求参数（仅 OpenAI 兼容接口）

    @field_validator("provider", "model", "base_url", "api_key", mode="before")
    @classmethod
    def _blank_to_str(cls, v):
        """配置文件里冒号后留空会解析为 None，按空字符串处理"""
        return "" if v is None else str(v).strip()

    @field_validator("extra_body", mode="before")
    @classmethod
    def _blank_to_dict(cls, v):
        return v or {}

    def public_dict(self) -> dict:
        """可返回给前端的配置（不含 api_key）"""
        return self.model_dump(exclude={"api_key"})


class SearchConfig(BaseModel):
    max_results: int = 200
    date_from: str = ""
    date_to: str = ""
    scope: str = "title_abstract"  # 关键词的检索范围: title / title_abstract / mesh / all
    sort: str = "balanced"  # 优先获取的依据: balanced / date / impact / relevance
    sources: list[str] = Field(default_factory=lambda: ["pubmed", "biorxiv"])


DEFAULT_ANALYSIS_PROMPT = """报告要求：
1. **研究现状概述**：总结该领域当前的研究状况和主要方向
2. **关键发现**：提炼文献中最重要的发现和结论
3. **技术路线对比**：如果存在不同的技术路线或方法，进行对比分析
4. **研究趋势**：分析该领域的发展趋势和未来方向
5. **局限性说明**：指出当前研究的主要局限性

注意事项：
- 综述报告的最后要列出所包含的所有文献列表
- 所有结论必须基于提供的文献内容，不要编造信息
- 使用专业但易懂的语言
- 如果文献数量较少，如实说明分析的局限性"""


class OutputConfig(BaseModel):
    format: str = "markdown"
    language: str = "zh"
    analysis_prompt: str = DEFAULT_ANALYSIS_PROMPT


class AuthConfig(BaseModel):
    enabled: bool = False  # 是否启用用户认证（局域网部署时开启）


class StorageConfig(BaseModel):
    data_dir: str = "data"  # 数据存储目录（相对于项目根目录，或绝对路径）


class AppConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)

    # API Keys（从环境变量加载）
    ncbi_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    patentsview_api_key: Optional[str] = None
    uspto_api_key: Optional[str] = None


def load_config(config_path: Optional[str] = None) -> AppConfig:
    """加载配置，合并 YAML 文件和环境变量"""
    config_data = {}

    # 加载 YAML 配置
    if config_path is None:
        config_path = str(PROJECT_ROOT / "config" / "default.yaml")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config_data = yaml.safe_load(f) or {}

    config = AppConfig(**config_data)

    # 数据目录可用环境变量覆盖（start.sh 在配置的目录不可用时会设置）
    if os.getenv("BIOSCHOLAR_DATA_DIR"):
        config.storage.data_dir = os.environ["BIOSCHOLAR_DATA_DIR"]

    # 从环境变量加载 API Keys
    config.ncbi_api_key = os.getenv("NCBI_API_KEY") or None
    config.openai_api_key = os.getenv("OPENAI_API_KEY") or None
    config.anthropic_api_key = os.getenv("ANTHROPIC_API_KEY") or None
    config.patentsview_api_key = os.getenv("PATENTSVIEW_API_KEY") or None
    config.uspto_api_key = os.getenv("USPTO_API_KEY") or None

    return config


def get_data_dir(config: AppConfig) -> Path:
    """解析数据存储目录：支持绝对路径和相对于项目根目录的相对路径"""
    d = Path(config.storage.data_dir)
    if not d.is_absolute():
        d = PROJECT_ROOT / d
    return d


def save_storage_config(data_dir: str, config_path: Optional[str] = None):
    """将 storage.data_dir 持久化写入 YAML 配置文件（只改这一行，保留文件中的注释）"""
    if config_path is None:
        config_path = str(PROJECT_ROOT / "config" / "default.yaml")

    config_data = {}
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            text = f.read()
        new_text, count = re.subn(
            r"^(\s+data_dir:).*$",
            lambda m: f"{m.group(1)} {json.dumps(data_dir, ensure_ascii=False)}",
            text, count=1, flags=re.MULTILINE,
        )
        if count:
            with open(config_path, "w", encoding="utf-8") as f:
                f.write(new_text)
            return
        config_data = yaml.safe_load(text) or {}

    if "storage" not in config_data:
        config_data["storage"] = {}
    config_data["storage"]["data_dir"] = data_dir

    with open(config_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)


def resolve_llm_api_key(config: AppConfig) -> str:
    """当前 provider 使用的 API Key：优先 llm.api_key，其次 .env"""
    if config.llm.api_key:
        return config.llm.api_key
    provider = config.llm.provider.lower()
    if provider == "anthropic":
        return config.anthropic_api_key or ""
    if provider == "openai":
        return config.openai_api_key or ""
    return ""


def create_llm(config: AppConfig):
    """根据配置创建 LangChain ChatModel"""
    cfg = config.llm
    provider = cfg.provider.lower()
    if provider not in ("openai", "anthropic", "local"):
        raise ValueError(f"不支持的 LLM provider: {provider}，可选: openai / anthropic / local")
    if not cfg.model:
        raise ValueError("未填写模型名称（config/default.yaml 的 llm.model）")
    if provider == "local" and not cfg.base_url:
        raise ValueError("local provider 需要配置 base_url（config/default.yaml 的 llm.base_url）")

    kwargs: dict = {
        "model": cfg.model,
        # 局域网服务通常不需要 Key，但客户端要求非空
        "api_key": resolve_llm_api_key(config) or "not-needed",
        "timeout": cfg.timeout,
        "max_retries": cfg.max_retries,
    }
    if cfg.base_url:
        kwargs["base_url"] = cfg.base_url
    if cfg.temperature is not None:
        kwargs["temperature"] = cfg.temperature
    if cfg.max_tokens:
        kwargs["max_tokens"] = cfg.max_tokens

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(**kwargs)

    # OpenAI 及所有兼容 OpenAI 接口的服务
    from langchain_openai import ChatOpenAI
    if cfg.extra_body:
        kwargs["extra_body"] = cfg.extra_body
    return ChatOpenAI(**kwargs)
