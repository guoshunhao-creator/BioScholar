"""BioScholar FastAPI 后端"""

import os
import json
import uuid
import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

# 修复 SSL 证书问题
if os.environ.get("SSL_CERT_FILE") and not os.path.exists(os.environ["SSL_CERT_FILE"]):
    import certifi
    os.environ["SSL_CERT_FILE"] = certifi.where()

from fastapi import FastAPI, HTTPException, Depends, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import sys as _sys
from bioscholars.config import load_config, create_llm, resolve_llm_api_key, PROJECT_ROOT, get_data_dir, save_storage_config

# 将项目根目录加入 Python 路径，以便引用 tools/ 模块
_proj_root = str(PROJECT_ROOT)
if _proj_root not in _sys.path:
    _sys.path.insert(0, _proj_root)

from tools.llm_monitor.backend import create_llm_router, LLMMonitorConfig
from bioscholars.models.article import Article
from bioscholars.models.session import Session, QueryRecord, SearchState, SourceProgress
from bioscholars.storage.session_store import SessionStore
from bioscholars.storage.article_cache import ArticleCache
from bioscholars.agents.data_acquire import _build_sources, fetch_article_details
from bioscholars.agents.analysis import (
    _format_articles_for_llm, count_fitting, estimate_tokens, generate_review,
)
from bioscholars.sources.boolean_query import SCOPE_LABELS
from bioscholars.sources.filters import SearchFilter, describe
from bioscholars.sources.topic import TopicScorer
from bioscholars.sources.ranking import SORT_OPTIONS, sort_articles
from bioscholars.sources.pmc_download import download_pubmed_pdf, download_biorxiv_pdf

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# 加载配置
config = load_config()
# LLM 在首次使用时才创建：检索是核心功能，不依赖 LLM 配置是否正确
llm = None


def _get_llm():
    global llm
    if llm is None:
        llm = create_llm(config)
    return llm


# 数据存储目录（从配置读取）
DATA_DIR = get_data_dir(config)

# 会话存储
store = SessionStore(DATA_DIR / "sessions")

# 本地文献缓存（只增不覆盖）
cache = ArticleCache(DATA_DIR / "cache" / "articles.json")

# PDF 下载目录
DOWNLOAD_DIR = DATA_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="BioScholar API", version="0.1.0")

# 不开放跨域访问：前端与后端同源（开发模式经 Vite 代理），否则任意网站都能读取本机服务的数据

# LLM 监控（独立工具模块）
def _build_llm_monitor_config() -> LLMMonitorConfig:
    """根据当前模型配置生成状态检测方式"""
    api_key = resolve_llm_api_key(config)
    if config.llm.provider.lower() == "anthropic":
        base = (config.llm.base_url or "https://api.anthropic.com").rstrip("/")
        return LLMMonitorConfig(
            models_url=f"{base}/v1/models",
            models_headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            default_model=config.llm.model,
        )

    base = (config.llm.base_url or "https://api.openai.com/v1").rstrip("/")
    return LLMMonitorConfig(
        models_url=f"{base}/models",
        models_headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        default_model=config.llm.model,
    )


_llm_monitor_config = _build_llm_monitor_config()


# --- 用户认证模块 ---

AUTH_ENABLED = config.auth.enabled

if AUTH_ENABLED:
    from bioscholars.auth.database import init_db, get_db, get_session_local
    from bioscholars.auth.models import User as AuthUser
    from bioscholars.auth.router import router as auth_router
    from bioscholars.auth.security import decode_token

    app.include_router(auth_router)

    @app.on_event("startup")
    async def startup_init_db():
        init_db()
        logger.info("认证数据库已初始化")


class CurrentUser:
    """当前用户信息（认证开启时从 JWT 获取，关闭时为默认用户）"""
    def __init__(self, id: str, display_name: str, department_id: int | None, role: str):
        self.id = id
        self.display_name = display_name
        self.department_id = department_id
        self.role = role


# 默认用户（认证关闭时使用）
_DEFAULT_USER = CurrentUser(id="", display_name="", department_id=None, role="admin")


async def get_current_user_optional(
    authorization: str | None = Header(None),
) -> CurrentUser:
    """可选认证依赖：开启认证时验证 JWT，关闭时返回默认用户"""
    if not AUTH_ENABLED:
        return _DEFAULT_USER

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "未提供认证令牌")

    token = authorization[7:]
    payload = decode_token(token)
    if not payload:
        raise HTTPException(401, "令牌无效或已过期")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(401, "令牌格式错误")

    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        user = db.query(AuthUser).filter(AuthUser.id == user_id).first()
        if not user:
            raise HTTPException(401, "用户不存在")
        return CurrentUser(
            id=user.id,
            display_name=user.display_name,
            department_id=user.department_id,
            role=user.role,
        )
    finally:
        db.close()


async def _check_llm_access(request: Request, user: CurrentUser = Depends(get_current_user_optional)):
    """模型状态需登录后查看，重启仅限管理员"""
    if request.method != "GET" and user.role != "admin":
        raise HTTPException(403, "仅管理员可操作")


app.include_router(
    create_llm_router(_llm_monitor_config), prefix="/api/llm", tags=["LLM 状态"],
    dependencies=[Depends(_check_llm_access)],
)


def _get_user_dept(owner_id: str) -> int | None:
    """查询用户所属部门（用于 team 可见性判断）"""
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        user = db.query(AuthUser).filter(AuthUser.id == owner_id).first()
        return user.department_id if user else None
    finally:
        db.close()


# --- 工具函数 ---

def _sse_event(data: dict) -> str:
    """格式化一条 SSE 事件"""
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _invoke_llm(messages: list, log_callback) -> str:
    """调用 LLM 并返回文本；等待较久时（如免费额度限流）定时提示"""
    task = asyncio.create_task(asyncio.to_thread(_get_llm().invoke, messages))
    elapsed = 0
    while True:
        done, _ = await asyncio.wait({task}, timeout=15)
        if done:
            return task.result().content
        elapsed += 15
        await log_callback("info", f"等待模型返回... ({elapsed}s，额度受限时会自动排队)")


# --- 请求/响应模型 ---

class CreateSessionRequest(BaseModel):
    name: str

class SearchRequest(BaseModel):
    query: str = ""
    max_results: int = 200
    sources: list[str] | None = None  # 不传则使用配置默认值
    date_from: str | None = None  # YYYY-MM-DD；不传则使用配置默认值，空串表示不限
    date_to: str | None = None    # YYYY-MM-DD
    filters: list[SearchFilter] = []  # 其他筛选条件
    scope: str | None = None  # 关键词的检索范围，不传则使用配置默认值
    sort: str | None = None  # 优先获取的依据，不传则使用配置默认值
    load_more: bool = False  # 继续获取最近一次检索的后续结果（忽略检索词、数据源与日期）
    use_ai: bool = False  # 是否用 LLM 优化检索词（仅在用户点击“AI 检索”时为 True）

class AnalyzeRequest(BaseModel):
    article_indices: list[int] | None = None  # 不传则分析全部
    focus: str = ""  # 用户指定的综述侧重方向

class QARequest(BaseModel):
    question: str
    history: list[dict] = []  # [{"role": "user/assistant", "content": "..."}]

class FetchDetailsRequest(BaseModel):
    article_indices: list[int]  # 需要获取摘要的文献索引

class UpdateConfigRequest(BaseModel):
    llm: dict | None = None       # {provider, model, temperature, base_url}
    search: dict | None = None    # {max_results}
    output: dict | None = None    # {language}


# --- 数据源定义 ---

ALL_SOURCES = [
    {"id": "pubmed", "name": "PubMed", "description": "生物医学文献数据库", "api_key_env": "NCBI_API_KEY", "key_required": False},
    {"id": "biorxiv", "name": "bioRxiv", "description": "生物学预印本服务器", "api_key_env": None, "key_required": False},
    {"id": "patentsview", "name": "PatentsView", "description": "美国专利全文数据库", "api_key_env": "PATENTSVIEW_API_KEY", "key_required": True},
    {"id": "uspto_odp", "name": "USPTO ODP", "description": "美国专利商标局开放数据", "api_key_env": "USPTO_API_KEY", "key_required": True},
]


@app.get("/api/config")
async def get_config(authorization: str | None = Header(None)):
    """返回当前配置（llm / search / output / auth）；未登录时只返回是否需要登录"""
    try:
        await get_current_user_optional(authorization)
    except HTTPException:
        return {"auth": {"enabled": AUTH_ENABLED}}
    return {
        "llm": config.llm.public_dict(),
        "search": {
            "max_results": config.search.max_results,
            "date_from": config.search.date_from,
            "date_to": config.search.date_to,
            "sort": config.search.sort,
            "scope": config.search.scope,
        },
        "output": {"language": config.output.language, "analysis_prompt": config.output.analysis_prompt},
        "auth": {"enabled": AUTH_ENABLED},
    }


@app.post("/api/config")
async def update_config(
    req: UpdateConfigRequest,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """部分更新配置"""
    global llm

    # 改接口地址会把已配置的 API Key 发往新地址，只允许管理员操作
    if req.llm and user.role != "admin":
        raise HTTPException(403, "仅管理员可修改模型配置")

    if req.search:
        if "max_results" in req.search:
            config.search.max_results = int(req.search["max_results"])
        if "date_from" in req.search:
            config.search.date_from = req.search["date_from"]
        if "date_to" in req.search:
            config.search.date_to = req.search["date_to"]

    if req.output:
        if "language" in req.output:
            config.output.language = req.output["language"]
        if "analysis_prompt" in req.output:
            config.output.analysis_prompt = req.output["analysis_prompt"]

    if req.llm:
        changed = False
        for key in ("provider", "model", "temperature", "base_url"):
            if key in req.llm:
                old_val = getattr(config.llm, key)
                new_val = req.llm[key]
                if key == "temperature" and new_val is not None:
                    new_val = float(new_val)
                if old_val != new_val:
                    setattr(config.llm, key, new_val)
                    changed = True
        if changed:
            llm = None  # 下次使用时按新配置创建
            logger.info("LLM 配置已更新: provider=%s, model=%s", config.llm.provider, config.llm.model)

    return {
        "llm": config.llm.public_dict(),
        "search": {
            "max_results": config.search.max_results,
            "date_from": config.search.date_from,
            "date_to": config.search.date_to,
            "sort": config.search.sort,
            "scope": config.search.scope,
        },
        "output": {"language": config.output.language, "analysis_prompt": config.output.analysis_prompt},
    }


@app.get("/api/sources")
async def list_sources(user: CurrentUser = Depends(get_current_user_optional)):
    """返回所有数据源及其状态"""
    result = []
    for s in ALL_SOURCES:
        enabled = s["id"] in config.search.sources
        has_key = True
        if s["api_key_env"]:
            has_key = bool(os.getenv(s["api_key_env"]))
        result.append({
            "id": s["id"],
            "name": s["name"],
            "description": s["description"],
            "enabled": enabled,
            "has_api_key": has_key,
            "api_key_env": s["api_key_env"],
            "key_required": s["key_required"],
        })
    return result


# --- 会话管理 ---

class UpdateVisibilityRequest(BaseModel):
    visibility: str  # "private" / "team" / "company"


def _check_session_access(session: Session, user: CurrentUser) -> bool:
    """检查用户是否有权访问该会话"""
    if not AUTH_ENABLED:
        return True
    if not session.owner_id:
        return True  # 旧数据，所有人可见
    if session.owner_id == user.id:
        return True
    if session.visibility == "company":
        return True
    if session.visibility == "team" and user.department_id is not None:
        owner_dept = _get_user_dept(session.owner_id)
        return owner_dept == user.department_id
    return False


def _load_session(session_id: str, user: CurrentUser) -> Session:
    """读取会话并检查权限"""
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if not _check_session_access(session, user):
        raise HTTPException(403, "无权访问该会话")
    return session


def _visible_session_names(user: CurrentUser) -> set[str] | None:
    """用户可见的会话名称；None 表示不限（未开启登录，或为管理员）"""
    if not AUTH_ENABLED or user.role == "admin":
        return None
    return {s.name for s in store.list_for_user(user.id, user.department_id, _get_user_dept)}


@app.get("/api/sessions")
async def list_sessions(user: CurrentUser = Depends(get_current_user_optional)):
    if AUTH_ENABLED:
        return store.list_for_user(user.id, user.department_id, _get_user_dept)
    return store.list_all()


@app.post("/api/sessions")
async def create_session(req: CreateSessionRequest, user: CurrentUser = Depends(get_current_user_optional)):
    session = Session(
        id=str(uuid.uuid4())[:8],
        name=req.name,
        owner_id=user.id,
        owner_name=user.display_name,
    )
    store.save(session)
    return {"id": session.id, "name": session.name}


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str, user: CurrentUser = Depends(get_current_user_optional)):
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if not _check_session_access(session, user):
        raise HTTPException(403, "无权访问该会话")
    return session


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str, user: CurrentUser = Depends(get_current_user_optional)):
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if AUTH_ENABLED and session.owner_id and session.owner_id != user.id and user.role != "admin":
        raise HTTPException(403, "只有创建者或管理员可以删除会话")
    if not store.delete(session_id):
        raise HTTPException(404, "会话不存在")
    return {"ok": True}


class RenameSessionRequest(BaseModel):
    name: str


@app.patch("/api/sessions/{session_id}/name")
async def rename_session(
    session_id: str,
    req: RenameSessionRequest,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """重命名会话（仅 owner 可操作）"""
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if AUTH_ENABLED and session.owner_id and session.owner_id != user.id:
        raise HTTPException(403, "只有创建者可以重命名")
    session.name = req.name.strip() or session.name
    store.save(session)
    return {"ok": True, "name": session.name}


@app.patch("/api/sessions/{session_id}/visibility")
async def update_visibility(
    session_id: str,
    req: UpdateVisibilityRequest,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """修改会话可见性（仅 owner 可操作）"""
    if req.visibility not in ("private", "team", "company"):
        raise HTTPException(400, "visibility 必须为 private / team / company")
    if req.visibility == "team" and AUTH_ENABLED and user.department_id is None:
        raise HTTPException(400, "您尚未分配部门，无法设置团队共享")
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if AUTH_ENABLED and session.owner_id and session.owner_id != user.id:
        raise HTTPException(403, "只有创建者可以修改可见性")
    store.update_visibility(session_id, req.visibility)
    return {"ok": True, "visibility": req.visibility}


@app.delete("/api/sessions/{session_id}/articles")
async def clear_session_articles(session_id: str, user: CurrentUser = Depends(get_current_user_optional)):
    """清空会话中的所有文献"""
    session = store.load(session_id)
    if not session:
        raise HTTPException(404, "会话不存在")
    if not _check_session_access(session, user):
        raise HTTPException(403, "无权操作该会话")
    session.articles = []
    session.last_search = None
    session.analysis = ""
    store.save(session)
    return {"ok": True}


# --- 增量检索（SSE 流式） ---

@app.post("/api/sessions/{session_id}/search")
async def search_in_session(session_id: str, req: SearchRequest, user: CurrentUser = Depends(get_current_user_optional)):
    session = _load_session(session_id, user)
    if req.scope and req.scope not in SCOPE_LABELS:
        raise HTTPException(400, f"scope 必须为 {' / '.join(SCOPE_LABELS)}")
    if req.sort and req.sort not in SORT_OPTIONS:
        raise HTTPException(400, f"sort 必须为 {' / '.join(SORT_OPTIONS)}")
    if req.load_more and not session.last_search:
        raise HTTPException(400, "没有可继续加载的检索")
    if not req.load_more and not req.query.strip():
        raise HTTPException(400, "检索词不能为空")

    queue: asyncio.Queue = asyncio.Queue()

    async def log_callback(level: str, message: str):
        await queue.put({
            "type": "log",
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })

    async def run_search():
        try:
            state = session.last_search
            if req.load_more:
                search_query = state.query
                await log_callback("info", f"加载更多: \"{search_query}\"")
                enabled_sources = [
                    name for name, p in state.sources.items() if p.cursor or p.failed
                ]
            else:
                search_query = req.query
                await log_callback("info", f"开始检索: \"{search_query}\"")
                enabled_sources = req.sources if req.sources is not None else config.search.sources
            sources = _build_sources(
                enabled_sources,
                ncbi_api_key=config.ncbi_api_key,
                patentsview_api_key=config.patentsview_api_key,
                uspto_api_key=config.uspto_api_key,
                metrics_file=DATA_DIR / "cache" / "journal_metrics.json",
            )
            if not sources:
                await log_callback("warning", "没有可用的数据源")
                await queue.put({"type": "complete", "new_count": 0, "total_count": len(session.articles), "query": search_query})
                return

            source_names = [s.name for s in sources]
            await log_callback("info", f"启用数据源: {', '.join(source_names)}")

            # 默认直接使用用户输入的检索词；用户点击“AI 检索”时才调用 LLM 优化
            from bioscholars.query_processor import (
                ProcessedQuery, direct_query, get_query_for_source, has_chinese, preprocess_query,
            )
            if req.load_more:
                processed = ProcessedQuery(
                    original=state.query, pubmed=state.pubmed,
                    keywords=state.keywords, patents=state.patents,
                )
            elif req.use_ai:
                try:
                    processed = await preprocess_query(
                        req.query, _get_llm(), log_callback, timeout=config.llm.query_timeout
                    )
                except Exception as e:
                    await log_callback("warning", f"大模型不可用: {e}，改用原始检索词")
                    processed = direct_query(req.query)
            else:
                processed = direct_query(req.query)
                if has_chinese(req.query):
                    await log_callback("warning",
                        "数据源均为英文，中文检索词可能找不到结果。请改用英文关键词，或点击“AI 检索”自动转换")

            if not req.load_more:
                # 日期参数：优先用请求中的，其次用全局配置
                state = SearchState(
                    query=req.query,
                    pubmed=processed.pubmed,
                    keywords=processed.keywords,
                    patents=processed.patents,
                    date_from=config.search.date_from if req.date_from is None else req.date_from,
                    date_to=config.search.date_to if req.date_to is None else req.date_to,
                    filters=[f for f in req.filters if f.value.strip()],
                    sort=req.sort or config.search.sort,
                    scope=req.scope or config.search.scope,
                )
                session.last_search = state

            await log_callback("info", f"检索范围: {SCOPE_LABELS.get(state.scope, state.scope)}")
            if conditions := describe(state.filters, state.date_from, state.date_to):
                await log_callback("info", f"筛选条件: {conditions}")

            # 去重键集合（含已有文献）
            def _article_key(article: Article) -> str:
                if article.patent_number:
                    return article.patent_number
                if article.doi:
                    return article.doi
                return f"{article.source}:{article.source_id}"

            existing = {_article_key(a): a for a in session.articles}
            total_added = 0
            lock = asyncio.Lock()

            async def search_one(source):
                """搜索单个数据源，完成后立即合并并推送到前端"""
                nonlocal total_added

                # 为支持进度回调的数据源注入回调
                if hasattr(source, 'progress_callback'):
                    async def _on_progress(msg, _name=source.name):
                        await log_callback("info", f"{_name}: {msg}")
                    source.progress_callback = _on_progress

                # 获取该数据源的优化查询
                query = get_query_for_source(processed, source.name)
                await log_callback("info", f"正在查询 {source.name}...")
                progress = state.sources.setdefault(source.name, SourceProgress())
                if state.filters and not source.supports_filters:
                    await log_callback("warning", f"{source.name} 只支持按时间筛选，其他条件对它不起作用")
                try:
                    coro = source.search_page(
                        query,
                        max_results=req.max_results,
                        date_from=state.date_from or None,
                        date_to=state.date_to or None,
                        cursor=progress.cursor,
                        sort=state.sort,
                        scope=state.scope,
                        filters=state.filters,
                    )

                    # 用定时心跳避免慢源静默
                    task = asyncio.create_task(coro)
                    elapsed = 0
                    while True:
                        done, _ = await asyncio.wait({task}, timeout=10)
                        if done:
                            break
                        elapsed += 10
                        await log_callback("info", f"{source.name} 仍在检索中... ({elapsed}s)")

                    page = task.result()
                except Exception as e:
                    progress.failed = True
                    await log_callback("error", f"{source.name} 检索失败: {e}")
                    return

                result = page.articles
                scorer = TopicScorer(query)
                for article in result:
                    article.topic_score = scorer.score(article)
                progress.failed = False
                progress.cursor = page.cursor
                progress.fetched += len(result)
                if page.total is not None:
                    progress.total = page.total
                hits = f"，共命中 {page.total} 篇" if page.total is not None else ""

                # 合并到 session（加锁防止并发写入冲突）
                async with lock:
                    added = 0
                    for article in result:
                        key = _article_key(article)
                        old = existing.get(key)
                        if old is None:
                            existing[key] = article
                            session.articles.append(article)
                            added += 1
                        else:
                            old.topic_score = article.topic_score
                            # 早先入库的文献可能缺少作者单位、期刊影响力，借重复检索补上
                            if not old.author_details and article.author_details:
                                old.affiliations = article.affiliations
                                old.author_details = article.author_details
                            if article.journal_impact is not None:
                                old.issn = article.issn
                                old.journal_impact = article.journal_impact
                                old.journal_citedness = article.journal_citedness
                                old.journal_h_index = article.journal_h_index
                    total_added += added

                    dup = len(result) - added
                    if dup > 0:
                        await log_callback("success", f"{source.name} 返回 {len(result)} 篇，新增 {added} 篇（{dup} 篇重复已去除）{hits}")
                    else:
                        await log_callback("success", f"{source.name} 返回 {len(result)} 篇文献{hits}")

                    sort_articles(session.articles, state.sort)

                    store.save(session)
                    cache.add_articles(result, session.name)

                    # 立即推送当前文献列表到前端
                    await queue.put({
                        "type": "articles",
                        "articles": [a.model_dump(mode="json") for a in session.articles],
                    })

            # 并行搜索，每个源完成后立即推送
            tasks = [asyncio.create_task(search_one(s)) for s in sources]
            await asyncio.gather(*tasks)

            # 记录查询
            if req.load_more and session.queries:
                session.queries[-1].new_articles_count += total_added
            else:
                session.queries.append(QueryRecord(
                    query=search_query,
                    new_articles_count=total_added,
                ))
            store.save(session)

            await log_callback("success", f"检索完成，当前会话共 {len(session.articles)} 篇文献")

            await queue.put({
                "type": "complete",
                "new_count": total_added,
                "total_count": len(session.articles),
                "query": search_query,
            })
        except Exception as e:
            logger.exception("搜索出错")
            await queue.put({
                "type": "log",
                "level": "error",
                "message": f"搜索出错: {e}",
                "timestamp": datetime.now().isoformat(),
            })
            await queue.put({"type": "error", "message": str(e)})
        finally:
            await queue.put(None)  # 结束信号

    async def event_stream():
        task = asyncio.create_task(run_search())
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_event(event)
        await task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- 获取文献详情/摘要（SSE 流式） ---

@app.post("/api/sessions/{session_id}/fetch-details")
async def fetch_details_in_session(session_id: str, req: FetchDetailsRequest, user: CurrentUser = Depends(get_current_user_optional)):
    session = _load_session(session_id, user)
    if not session.articles:
        raise HTTPException(400, "会话中没有文献")

    # 提取指定索引的文献
    selected = [session.articles[i] for i in req.article_indices if i < len(session.articles)]
    if not selected:
        raise HTTPException(400, "无有效的文献索引")

    queue: asyncio.Queue = asyncio.Queue()

    async def log_callback(level: str, message: str):
        await queue.put({
            "type": "log",
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })

    async def run_fetch():
        try:
            updated = await fetch_article_details(
                articles=selected,
                ncbi_api_key=config.ncbi_api_key,
                log_callback=log_callback,
            )

            # 将获取到的详情写回 session
            detail_map = {a.source_id: a for a in updated}
            for i in req.article_indices:
                if i < len(session.articles):
                    art = session.articles[i]
                    if art.source_id in detail_map:
                        session.articles[i] = detail_map[art.source_id]

            store.save(session)

            # 更新本地缓存
            cache.add_articles(updated, session.name)

            await queue.put({
                "type": "complete",
                "updated_count": len(updated),
            })
        except Exception as e:
            logger.exception("获取详情出错")
            await log_callback("error", f"获取详情出错: {e}")
            await queue.put({"type": "error", "message": str(e)})
        finally:
            await queue.put(None)

    async def event_stream():
        task = asyncio.create_task(run_fetch())
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_event(event)
        await task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- 综述生成（SSE 流式） ---

@app.post("/api/sessions/{session_id}/analyze")
async def analyze_session(session_id: str, req: AnalyzeRequest = AnalyzeRequest(), user: CurrentUser = Depends(get_current_user_optional)):
    session = _load_session(session_id, user)
    if not session.articles:
        raise HTTPException(400, "会话中没有文献，请先执行检索")

    # 根据索引筛选文献
    if req.article_indices is not None:
        selected = [session.articles[i] for i in req.article_indices if i < len(session.articles)]
    else:
        selected = list(session.articles)

    if not selected:
        raise HTTPException(400, "筛选后无文献可分析")

    queue: asyncio.Queue = asyncio.Queue()

    async def log_callback(level: str, message: str):
        await queue.put({
            "type": "log",
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })

    async def run_analyze():
        from langchain_core.messages import HumanMessage, SystemMessage as SM

        async def invoke(system: str, user: str) -> str:
            return await _invoke_llm([SM(content=system), HumanMessage(content=user)], log_callback)

        try:
            article_count = len(selected)

            # 附加要求：输出语言、用户指定的侧重方向
            extra = ""
            if config.output.language == "en":
                extra += "\n\nIMPORTANT: Write the entire report in English."
            focus = req.focus.strip()
            if focus:
                extra += f"\n\n用户特别要求综述侧重以下方向：{focus}\n请围绕这一方向组织综述结构和重点分析。"
                await log_callback("info", f"综述侧重: {focus}")

            analysis = await generate_review(
                [a.model_dump(mode="json") for a in selected],
                invoke,
                log_callback,
                user_prompt=config.output.analysis_prompt,
                extra_instructions=extra,
                max_input_tokens=config.llm.max_input_tokens,
            )

            session.analysis = analysis
            store.save(session)

            await log_callback("success", "综述生成完成")
            await queue.put({
                "type": "complete",
                "analysis": analysis,
                "article_count": article_count,
            })
        except Exception as e:
            logger.exception("综述生成出错")
            await log_callback("error", f"综述生成出错: {e}")
            await queue.put({"type": "error", "message": str(e)})
        finally:
            await queue.put(None)

    async def event_stream():
        task = asyncio.create_task(run_analyze())
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_event(event)
        await task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- 文献问答（SSE 流式） ---

QA_SYSTEM_PROMPT = """你是一位专业的生物医药文献分析助手。基于以下 {n} 篇文献回答用户问题。

回答要求：
- 引用文献时使用编号如 [1]、[3]
- 如果文献中无相关信息，如实说明
- 简洁专业{lang_note}

---
文献列表：
{articles_text}
"""


@app.post("/api/sessions/{session_id}/qa")
async def qa_in_session(session_id: str, req: QARequest, user: CurrentUser = Depends(get_current_user_optional)):
    session = _load_session(session_id, user)
    if not session.articles:
        raise HTTPException(400, "会话中没有文献，请先执行检索")

    queue: asyncio.Queue = asyncio.Queue()

    async def log_callback(level: str, message: str):
        await queue.put({
            "type": "log",
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })

    async def run_qa():
        from langchain_core.messages import HumanMessage, SystemMessage as SM, AIMessage

        try:
            articles_data = [a.model_dump(mode="json") for a in session.articles]

            # 历史对话只带最近的部分，其余额度留给文献
            max_tokens = config.llm.max_input_tokens
            history: list[dict] = []
            history_tokens = 0
            for msg in reversed(req.history):
                history_tokens += estimate_tokens(msg.get("content", ""))
                if history_tokens > max_tokens // 4:
                    break
                history.insert(0, msg)
            budget = max_tokens - sum(estimate_tokens(m.get("content", "")) for m in history)

            n = count_fitting(articles_data, budget)
            if n < len(articles_data):
                await log_callback("warning",
                    f"文献较多，受模型输入上限限制，本次只依据最新的 {n} 篇回答（共 {len(articles_data)} 篇）")
            articles_text = _format_articles_for_llm(articles_data[:n], budget)

            lang = config.output.language
            lang_note = ""
            if lang == "en":
                lang_note = "\n- Write the entire answer in English"

            system_content = QA_SYSTEM_PROMPT.format(
                n=n,
                articles_text=articles_text,
                lang_note=lang_note,
            )

            await log_callback("info", f"基于 {n} 篇文献回答问题...")

            messages = [SM(content=system_content)]
            # 加入历史对话
            for msg in history:
                if msg.get("role") == "user":
                    messages.append(HumanMessage(content=msg["content"]))
                elif msg.get("role") == "assistant":
                    messages.append(AIMessage(content=msg["content"]))
            # 当前问题
            messages.append(HumanMessage(content=req.question))

            input_chars = sum(len(m.content) for m in messages)
            await log_callback("info", f"调用 LLM（输入约 {input_chars} 字符）...")

            answer = await _invoke_llm(messages, log_callback)

            # 持久化问答记录
            from bioscholars.models.session import QAMessage as QAMsg
            session.qa_history.append(QAMsg(role="user", content=req.question))
            session.qa_history.append(QAMsg(role="assistant", content=answer))
            store.save(session)

            await log_callback("success", "回答生成完成")
            await queue.put({
                "type": "complete",
                "answer": answer,
            })
        except Exception as e:
            logger.exception("问答出错")
            await log_callback("error", f"问答出错: {e}")
            await queue.put({"type": "error", "message": str(e)})
        finally:
            await queue.put(None)

    async def event_stream():
        task = asyncio.create_task(run_qa())
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_event(event)
        await task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- 本地文献缓存 ---

@app.get("/api/cache")
async def cache_stats(user: CurrentUser = Depends(get_current_user_optional)):
    """缓存统计：总文献数和 session 列表（只列出用户可见的会话）"""
    visible = _visible_session_names(user)
    return {
        "total": cache.count(),
        "sessions": [n for n in cache.get_sessions() if visible is None or n in visible],
    }


@app.get("/api/cache/articles")
async def cache_articles(
    session: str | None = None,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """获取缓存文献，可按 session 名称筛选；不透露用户无权查看的会话"""
    visible = _visible_session_names(user)
    if visible is None:
        return cache.get_articles(session_name=session)
    if session is not None and session not in visible:
        raise HTTPException(403, "无权访问该会话")
    return [
        {**item, "sessions": [n for n in item.get("sessions", []) if n in visible]}
        for item in cache.get_articles(session_name=session)
    ]


@app.delete("/api/cache")
async def clear_cache(user: CurrentUser = Depends(get_current_user_optional)):
    """清空本地文献缓存（仅管理员）"""
    if AUTH_ENABLED and user.role != "admin":
        raise HTTPException(403, "仅管理员可清空缓存")
    removed = cache.clear()
    return {"ok": True, "removed": removed}


# --- 全文下载 ---

@app.get("/api/download/{source}/{source_id:path}")
async def download_article(
    source: str,
    source_id: str,
    doi: str | None = None,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """下载文献全文 PDF

    - pubmed: 通过 PMC 开放获取服务下载
    - biorxiv: 通过 DOI 构造 PDF 链接下载
    """
    from fastapi.responses import FileResponse

    if source == "pubmed":
        if not source_id.isdigit():
            raise HTTPException(400, "PMID 格式错误")
        pdf_path = await download_pubmed_pdf(
            pmid=source_id,
            download_dir=DOWNLOAD_DIR,
            api_key=config.ncbi_api_key,
        )
        if not pdf_path:
            raise HTTPException(404, "该文献无开放获取全文（不在 PMC OA 子集中）")
        cache.mark_downloaded(source, source_id, pdf_path.name)
        return FileResponse(
            pdf_path,
            media_type="application/pdf",
            filename=pdf_path.name,
        )

    elif source == "biorxiv":
        if not doi:
            raise HTTPException(400, "bioRxiv 下载需要 DOI 参数")
        pdf_path = await download_biorxiv_pdf(
            doi=doi,
            download_dir=DOWNLOAD_DIR,
        )
        if not pdf_path:
            raise HTTPException(404, "bioRxiv PDF 下载失败")
        cache.mark_downloaded(source, source_id, pdf_path.name)
        return FileResponse(
            pdf_path,
            media_type="application/pdf",
            filename=pdf_path.name,
        )

    else:
        raise HTTPException(400, f"暂不支持 {source} 来源的全文下载")


# --- 全网搜索 PDF 全文（SSE 流式） ---

@app.get("/api/search-pdf/{source}/{source_id}")
async def search_pdf_online(
    source: str,
    source_id: str,
    doi: str | None = None,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """全网搜索 PDF 全文

    当 PMC OA 下载失败后，通过 Semantic Scholar 搜索 OA PDF。
    SSE 流式返回搜索进度和结果。
    """
    if not doi:
        raise HTTPException(400, "搜索全文需要 DOI 参数")

    queue: asyncio.Queue = asyncio.Queue()

    async def log_callback(level: str, message: str):
        await queue.put({
            "type": "log",
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })

    async def run_search():
        from bioscholars.sources.pdf_finder import search_pdf_fulltext
        from bioscholars.sources.pmc_download import download_pdf

        try:
            pmid = source_id if source == "pubmed" else None

            result = await search_pdf_fulltext(doi=doi, pmid=pmid, log=log_callback)

            if not result:
                await queue.put({"type": "complete", "found": False})
                return

            # 找到 PDF URL，尝试下载
            await log_callback("info", f"正在下载 PDF...")

            # 命名与原有一致，后续调原有下载端点可命中缓存
            if source == "pubmed":
                pdf_path = DOWNLOAD_DIR / f"pubmed_{source_id}.pdf"
            elif source == "biorxiv":
                safe_name = doi.replace("/", "_")
                pdf_path = DOWNLOAD_DIR / f"biorxiv_{safe_name}.pdf"
            else:
                pdf_path = DOWNLOAD_DIR / f"{source}_{source_id}_oa.pdf"

            try:
                await download_pdf(result.pdf_url, pdf_path)
                cache.mark_downloaded(source, source_id, pdf_path.name)
                await log_callback("success", f"PDF 下载成功: {pdf_path.name}")
                await queue.put({
                    "type": "complete",
                    "found": True,
                    "pdf_url": result.pdf_url,
                    "found_via": result.found_via,
                    "filename": pdf_path.name,
                })
            except Exception as e:
                await log_callback("error", f"PDF 下载失败: {e}")
                # 下载失败仍返回 URL 让用户手动访问
                await queue.put({
                    "type": "complete",
                    "found": True,
                    "pdf_url": result.pdf_url,
                    "found_via": result.found_via,
                    "download_failed": True,
                    "error": str(e),
                })

        except Exception as e:
            logger.exception("全文搜索出错")
            await log_callback("error", f"搜索出错: {e}")
            await queue.put({"type": "error", "message": str(e)})
        finally:
            await queue.put(None)

    async def event_stream():
        task = asyncio.create_task(run_search())
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_event(event)
        await task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- 系统设置（管理员） ---

class UpdateStorageRequest(BaseModel):
    data_dir: str


@app.get("/api/system/storage")
async def get_storage_settings(user: CurrentUser = Depends(get_current_user_optional)):
    """获取当前存储路径设置"""
    if AUTH_ENABLED and user.role != "admin":
        raise HTTPException(403, "仅管理员可查看系统设置")
    return {
        "data_dir": config.storage.data_dir,
        "resolved_path": str(get_data_dir(config)),
    }


@app.put("/api/system/storage")
async def update_storage_settings(
    req: UpdateStorageRequest,
    user: CurrentUser = Depends(get_current_user_optional),
):
    """修改存储路径（管理员）。自动迁移旧数据到新路径。"""
    global DATA_DIR, store, cache, DOWNLOAD_DIR

    if AUTH_ENABLED and user.role != "admin":
        raise HTTPException(403, "仅管理员可修改系统设置")

    new_dir = req.data_dir.strip()
    if not new_dir:
        raise HTTPException(400, "存储路径不能为空")

    # 解析实际路径
    d = Path(new_dir)
    if not d.is_absolute():
        d = PROJECT_ROOT / d

    old_dir = DATA_DIR

    # 新旧路径相同，无需操作
    if d.resolve() == old_dir.resolve():
        return {
            "ok": True,
            "data_dir": new_dir,
            "resolved_path": str(d),
            "migrated": False,
        }

    # 创建新目录
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        raise HTTPException(400, f"无法创建目录: {e}")

    # 迁移旧数据到新路径
    import shutil
    migrated_items = []
    for sub in ("sessions", "cache", "downloads"):
        src = old_dir / sub
        dst = d / sub
        if not src.exists():
            continue
        if dst.exists():
            # 目标已有同名目录，逐文件合并（不覆盖已存在的文件）
            for item in src.iterdir():
                target = dst / item.name
                if not target.exists():
                    if item.is_dir():
                        shutil.copytree(item, target)
                    else:
                        shutil.copy2(item, target)
            migrated_items.append(f"{sub}(合并)")
        else:
            shutil.copytree(src, dst)
            migrated_items.append(sub)

    logger.info("数据迁移完成: %s → %s, 迁移目录: %s", old_dir, d, migrated_items)

    # 更新内存配置
    config.storage.data_dir = new_dir

    # 持久化到 yaml
    save_storage_config(new_dir)

    # 重新初始化存储对象
    DATA_DIR = d
    store = SessionStore(DATA_DIR / "sessions")
    cache = ArticleCache(DATA_DIR / "cache" / "articles.json")
    DOWNLOAD_DIR = DATA_DIR / "downloads"
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("存储路径已更新: %s → %s", old_dir, d)

    return {
        "ok": True,
        "data_dir": new_dir,
        "resolved_path": str(d),
        "migrated": True,
        "migrated_items": migrated_items,
    }


# --- 静态文件托管（生产模式） ---
# 当 web/dist 存在时，由后端直接托管前端构建产物

_dist_dir = (PROJECT_ROOT / "web" / "dist").resolve()


def _static_file(path: str) -> Path:
    """网页文件的实际路径；越出网页目录（如 ../../config）或不存在时返回首页"""
    try:
        file = (_dist_dir / path).resolve()
        if file.is_relative_to(_dist_dir) and file.is_file():
            return file
    except (OSError, ValueError):
        pass
    return _dist_dir / "index.html"


if _dist_dir.is_dir():
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse as _FileResp

    @app.get("/{path:path}")
    async def serve_spa(path: str):
        """SPA 回退：优先返回静态文件，否则返回 index.html"""
        return _FileResp(_static_file(path))

    logger.info("已启用前端静态文件托管: %s", _dist_dir)
