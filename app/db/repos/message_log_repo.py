"""消息归档数据访问层

操作 message_logs 集合，带 TTL 自动过期。
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.collection import Collection

from app.db.database import Database

logger = logging.getLogger(__name__)

_DEFAULT_RETENTION_DAYS = 90


class MessageLogRepository:
    """消息归档 CRUD"""

    def __init__(self, db: Database, retention_days: int = _DEFAULT_RETENTION_DAYS) -> None:
        self._col: Collection = db.db.message_logs
        self._retention_days = retention_days

    def insert(self, msg: dict) -> None:
        """插入一条消息记录，自动设置 TTL 过期时间"""
        now = datetime.now(tz=timezone.utc)
        msg.setdefault("created_at", now)
        msg["expire_at"] = now + timedelta(days=self._retention_days)
        self._col.insert_one(msg)

    def insert_many(self, msgs: list[dict]) -> None:
        """批量插入消息记录"""
        now = datetime.now(tz=timezone.utc)
        for msg in msgs:
            msg.setdefault("created_at", now)
            msg["expire_at"] = now + timedelta(days=self._retention_days)
        if msgs:
            self._col.insert_many(msgs)

    def get_by_conversation(
        self, conversation_id: str, limit: int = 50, skip: int = 0
    ) -> list[dict]:
        """获取某个对话的消息历史（按时间倒序）"""
        return list(
            self._col.find({"conversation_id": conversation_id})
            .sort("timestamp", -1)
            .skip(skip)
            .limit(limit)
        )

    def get_by_chat_name(
        self, chat_name: str, limit: int = 50, skip: int = 0
    ) -> list[dict]:
        """按 chat_name 获取消息历史"""
        return list(
            self._col.find({"chat_name": chat_name})
            .sort("timestamp", -1)
            .skip(skip)
            .limit(limit)
        )

    def get_by_sender(self, sender_name: str, limit: int = 50) -> list[dict]:
        """获取某个发送者的消息"""
        return list(
            self._col.find({"sender_name": sender_name})
            .sort("timestamp", -1)
            .limit(limit)
        )

    def search(self, keyword: str, limit: int = 50) -> list[dict]:
        """全文搜索消息内容"""
        return list(
            self._col.find({"$text": {"$search": keyword}}).limit(limit)
        )

    def count_by_date(self, conversation_id: str) -> list[dict]:
        """按日期统计消息数量（聚合管道）"""
        return list(
            self._col.aggregate(
                [
                    {"$match": {"conversation_id": conversation_id}},
                    {
                        "$group": {
                            "_id": {
                                "$dateToString": {
                                    "format": "%Y-%m-%d",
                                    "date": "$timestamp",
                                }
                            },
                            "count": {"$sum": 1},
                        }
                    },
                    {"$sort": {"_id": -1}},
                ]
            )
        )

    def count(self) -> int:
        return self._col.count_documents({})
