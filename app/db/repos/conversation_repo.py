"""对话数据访问层

操作 conversations 集合，每个对话一个文档。
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from pymongo.collection import Collection

from app.db.database import Database

logger = logging.getLogger(__name__)


class ConversationRepository:
    """对话 CRUD"""

    def __init__(self, db: Database) -> None:
        self._col: Collection = db.db.conversations

    def upsert(self, conv: dict) -> None:
        """插入或更新对话"""
        conv["updated_at"] = datetime.now(tz=timezone.utc)
        self._col.update_one(
            {"_id": conv.get("_id", f"conv_{conv.get('chat_name')}")},
            {"$set": conv, "$setOnInsert": {"created_at": datetime.now(tz=timezone.utc)}},
            upsert=True,
        )

    def get_by_chat_name(self, chat_name: str) -> Optional[dict]:
        """按对话名称查找"""
        return self._col.find_one({"chat_name": chat_name})

    def get_monitored(self) -> list[dict]:
        """获取所有正在监控的对话"""
        return list(self._col.find({"monitor.is_monitored": True}))

    def get_all(self, chat_type: Optional[str] = None) -> list[dict]:
        """获取所有对话，可按类型过滤"""
        query: dict = {}
        if chat_type:
            query["chat_type"] = chat_type
        return list(self._col.find(query))

    def update_last_message(
        self, chat_name: str, preview: str, unread_count: int = 0
    ) -> None:
        """更新对话的最后消息和未读数"""
        now = datetime.now(tz=timezone.utc)
        self._col.update_one(
            {"chat_name": chat_name},
            {
                "$set": {
                    "last_message_time": now,
                    "last_message_preview": preview,
                    "unread_count": unread_count,
                    "updated_at": now,
                }
            },
        )

    def set_monitor(self, chat_name: str, is_monitored: bool) -> None:
        """设置对话监控状态"""
        self._col.update_one(
            {"chat_name": chat_name},
            {"$set": {"monitor.is_monitored": is_monitored, "updated_at": datetime.now(tz=timezone.utc)}},
        )

    def count(self) -> int:
        return self._col.count_documents({})
