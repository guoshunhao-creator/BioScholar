"""SQLite 数据库引擎与会话管理"""

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session

from bioscholars.config import PROJECT_ROOT

DB_PATH = PROJECT_ROOT / "data" / "auth.db"


class Base(DeclarativeBase):
    pass


# 延迟初始化，确保 data 目录已存在
_engine = None
_SessionLocal = None


def _get_engine():
    global _engine
    if _engine is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(
            f"sqlite:///{DB_PATH}",
            connect_args={"check_same_thread": False},
        )
    return _engine


def get_session_local():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=_get_engine(), autoflush=False, expire_on_commit=False)
    return _SessionLocal


def init_db():
    """创建所有表（如果不存在）"""
    from bioscholars.auth.models import User, Department  # noqa: F401
    Base.metadata.create_all(bind=_get_engine())


def get_db():
    """FastAPI 依赖注入：获取数据库会话"""
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
