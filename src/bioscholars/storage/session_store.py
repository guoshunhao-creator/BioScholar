"""会话持久化存储（JSON 文件）"""

import json
import logging
from pathlib import Path
from typing import Callable

from bioscholars.models.session import Session, SessionSummary

logger = logging.getLogger(__name__)


class SessionStore:
    """基于 JSON 文件的会话存储"""

    def __init__(self, data_dir: str | Path):
        self._dir = Path(data_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def save(self, session: Session) -> None:
        path = self._path(session.id)
        path.write_text(
            session.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def load(self, session_id: str) -> Session | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Session(**data)
        except Exception as e:
            logger.error("加载会话 %s 失败: %s", session_id, e)
            return None

    def delete(self, session_id: str) -> bool:
        path = self._path(session_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def _to_summary(self, session: Session) -> SessionSummary:
        return SessionSummary(
            id=session.id,
            name=session.name,
            created_at=session.created_at,
            query_count=len(session.queries),
            article_count=len(session.articles),
            has_analysis=bool(session.analysis),
            owner_name=session.owner_name,
            visibility=session.visibility,
        )

    def list_all(self) -> list[SessionSummary]:
        """列出所有会话（无认证模式下使用）"""
        summaries = []
        for path in sorted(self._dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                session = Session(**data)
                summaries.append(self._to_summary(session))
            except Exception as e:
                logger.warning("读取会话文件 %s 失败: %s", path.name, e)
        return summaries

    def list_for_user(self, user_id: str, department_id: int | None,
                      get_user_dept: Callable | None = None) -> list[SessionSummary]:
        """列出用户可见的会话

        可见性规则：
        1. 自己创建的（任何 visibility）
        2. 同部门的 team 会话
        3. 所有 company 会话
        4. 旧数据（owner_id 为空）对所有人可见
        """
        summaries = []
        for path in sorted(self._dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                session = Session(**data)

                visible = False
                if not session.owner_id:
                    # 旧数据，对所有人可见
                    visible = True
                elif session.owner_id == user_id:
                    # 自己的会话
                    visible = True
                elif session.visibility == "company":
                    # 全公司可见
                    visible = True
                elif session.visibility == "team" and department_id is not None:
                    # 同部门可见：需要查询会话 owner 的部门
                    if get_user_dept:
                        owner_dept = get_user_dept(session.owner_id)
                        if owner_dept == department_id:
                            visible = True

                if visible:
                    summaries.append(self._to_summary(session))
            except Exception as e:
                logger.warning("读取会话文件 %s 失败: %s", path.name, e)
        return summaries

    def update_visibility(self, session_id: str, visibility: str) -> bool:
        """更新会话可见性"""
        session = self.load(session_id)
        if not session:
            return False
        session.visibility = visibility
        self.save(session)
        return True
