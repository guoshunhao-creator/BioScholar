"""研究会话数据模型"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from bioscholars.models.article import Article
from bioscholars.sources.filters import SearchFilter


class QueryRecord(BaseModel):
    """单次查询记录"""
    query: str
    timestamp: datetime = Field(default_factory=datetime.now)
    new_articles_count: int = 0


class SourceProgress(BaseModel):
    """某个数据源的检索进度"""
    total: Optional[int] = None    # 命中总数，None 表示该数据源不提供
    fetched: int = 0               # 已获取篇数（含与会话中已有文献重复的）
    cursor: Optional[str] = None   # 下一页的位置，None 表示没有更多
    failed: bool = False           # 最近一次请求失败，“加载更多”时会从原位置重试


class SearchState(BaseModel):
    """最近一次检索的条件与进度，供“加载更多”继续使用（不会再次调用 LLM）"""
    query: str
    pubmed: str
    keywords: list[str] = Field(default_factory=list)
    patents: str = ""
    date_from: str = ""
    date_to: str = ""
    sort: str = "relevance"   # 优先获取的依据
    scope: str = "title_abstract"   # 关键词的检索范围
    filters: list[SearchFilter] = Field(default_factory=list)
    sources: dict[str, SourceProgress] = Field(default_factory=dict)


class QAMessage(BaseModel):
    """问答消息"""
    role: str  # "user" / "assistant"
    content: str
    timestamp: datetime = Field(default_factory=datetime.now)


class Session(BaseModel):
    """研究会话：累积多次查询的文献，用于增量分析"""
    id: str
    name: str
    created_at: datetime = Field(default_factory=datetime.now)
    queries: list[QueryRecord] = Field(default_factory=list)
    articles: list[Article] = Field(default_factory=list)
    last_search: Optional[SearchState] = None
    analysis: str = ""
    qa_history: list[QAMessage] = Field(default_factory=list)
    # RBAC 字段（向后兼容，空串表示旧数据）
    owner_id: str = ""
    owner_name: str = ""
    visibility: str = "private"  # "private" / "team" / "company"


class SessionSummary(BaseModel):
    """会话摘要（列表展示用，不含完整文献数据）"""
    id: str
    name: str
    created_at: datetime
    query_count: int
    article_count: int
    has_analysis: bool
    owner_name: str = ""
    visibility: str = "private"
