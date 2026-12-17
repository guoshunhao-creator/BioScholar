"""本地文献缓存（只增不覆盖）

将所有查询结果持久化到一个 JSON 文件中，逐步积累成本地文献数据库。
- 新文献：追加到数组
- 已有文献：仅更新 sessions 列表，并补上缺少的作者单位
- 去重键：patent_number > doi > source:source_id
"""

import json
import logging
from datetime import datetime
from pathlib import Path

from bioscholars.models.article import Article

logger = logging.getLogger(__name__)


def _dedup_key(article_data: dict) -> str:
    """从文献字典生成去重键"""
    if article_data.get("patent_number"):
        return article_data["patent_number"]
    elif article_data.get("doi"):
        return article_data["doi"]
    else:
        return f"{article_data['source']}:{article_data['source_id']}"


def _dedup_key_from_article(article: Article) -> str:
    """从 Article 对象生成去重键"""
    if article.patent_number:
        return article.patent_number
    elif article.doi:
        return article.doi
    else:
        return f"{article.source}:{article.source_id}"


class ArticleCache:
    """基于 JSON 文件的本地文献缓存，只增不覆盖"""

    def __init__(self, cache_file: Path):
        self._file = cache_file
        self._file.parent.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> list[dict]:
        """加载全部缓存文献"""
        if not self._file.exists():
            return []
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception as e:
            logger.error("读取缓存文件失败: %s", e)
            return []

    def add_articles(self, articles: list[Article], session_name: str) -> int:
        """将文献追加到缓存，返回新增数量

        - 新文献：追加并记录 session_name 和入库时间
        - 已有文献：仅将 session_name 追加到 sessions 列表
        """
        cached = self.load_all()

        # 建立去重索引：key → 在 cached 中的下标
        key_index: dict[str, int] = {}
        for i, item in enumerate(cached):
            key_index[_dedup_key(item)] = i

        new_count = 0
        now = datetime.now().isoformat()

        for article in articles:
            key = _dedup_key_from_article(article)
            if key in key_index:
                # 已有文献，仅更新 sessions
                idx = key_index[key]
                sessions = cached[idx].get("sessions", [])
                if session_name not in sessions:
                    sessions.append(session_name)
                    cached[idx]["sessions"] = sessions
                if article.author_details and not cached[idx].get("author_details"):
                    data = article.model_dump(mode="json")
                    cached[idx]["affiliations"] = data["affiliations"]
                    cached[idx]["author_details"] = data["author_details"]
            else:
                # 新文献，追加
                data = article.model_dump(mode="json")
                data["sessions"] = [session_name]
                data["cached_at"] = now
                key_index[key] = len(cached)
                cached.append(data)
                new_count += 1

        # 写回文件
        self._file.write_text(
            json.dumps(cached, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        logger.info(
            "本地缓存更新: 新增 %d 篇，总计 %d 篇",
            new_count, len(cached),
        )
        return new_count

    def get_sessions(self) -> list[str]:
        """获取所有出现过的 session 名称"""
        cached = self.load_all()
        sessions: set[str] = set()
        for item in cached:
            for s in item.get("sessions", []):
                sessions.add(s)
        return sorted(sessions)

    def get_articles(self, session_name: str | None = None) -> list[dict]:
        """获取缓存文献，可按 session 名称筛选"""
        cached = self.load_all()
        if session_name is None:
            return cached
        return [
            item for item in cached
            if session_name in item.get("sessions", [])
        ]

    def mark_downloaded(self, source: str, source_id: str, pdf_file: str) -> bool:
        """标记文献已下载，记录 PDF 文件名

        通过 source + source_id 定位文献（精确匹配）。
        返回是否找到并更新。
        """
        cached = self.load_all()
        updated = False

        for item in cached:
            if item.get("source") == source and item.get("source_id") == source_id:
                item["pdf_file"] = pdf_file
                updated = True
                break

        if updated:
            self._file.write_text(
                json.dumps(cached, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            logger.info("缓存已关联 PDF: %s/%s → %s", source, source_id, pdf_file)

        return updated

    def count(self) -> int:
        """返回缓存文献总数"""
        return len(self.load_all())

    def clear(self) -> int:
        """清空全部缓存，返回被清除的文献数"""
        count = self.count()
        if self._file.exists():
            self._file.unlink()
        logger.info("本地缓存已清空，共删除 %d 篇文献", count)
        return count
