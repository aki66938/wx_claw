"""好友数据访问层

操作 contacts 集合，每个好友一个文档，chat_name 作为主键。
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from pymongo.collection import Collection

from app.db.database import Database

logger = logging.getLogger(__name__)


class ContactRepository:
    """好友 CRUD"""

    def __init__(self, db: Database) -> None:
        self._col: Collection = db.db.contacts

    def upsert(self, contact: dict) -> None:
        """插入或更新好友信息（整文档 $set）"""
        contact["updated_at"] = datetime.now(tz=timezone.utc)
        self._col.update_one(
            {"_id": contact.get("_id", contact.get("chat_name"))},
            {"$set": contact, "$setOnInsert": {"first_seen": datetime.now(tz=timezone.utc)}},
            upsert=True,
        )

    def get_by_chat_name(self, chat_name: str) -> Optional[dict]:
        """按对话名称查找"""
        return self._col.find_one({"chat_name": chat_name})

    def get_all(self, contact_type: Optional[str] = None) -> list[dict]:
        """获取所有好友，可按类型过滤"""
        query: dict = {}
        if contact_type:
            query["contact_type"] = contact_type
        return list(self._col.find(query))

    def update_settings(self, chat_name: str, **kwargs) -> None:
        """更新好友设置（免打扰、置顶等）"""
        updates = {f"settings.{k}": v for k, v in kwargs.items()}
        updates["updated_at"] = datetime.now(tz=timezone.utc)
        self._col.update_one({"chat_name": chat_name}, {"$set": updates})

    def count(self) -> int:
        return self._col.count_documents({})

    def delete(self, chat_name: str) -> None:
        self._col.delete_one({"chat_name": chat_name})
