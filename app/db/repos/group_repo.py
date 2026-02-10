"""群聊数据访问层

操作 groups 集合，每个群聊一个文档，群成员作为内嵌数组。
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from pymongo.collection import Collection

from app.db.database import Database

logger = logging.getLogger(__name__)


class GroupRepository:
    """群聊 CRUD"""

    def __init__(self, db: Database) -> None:
        self._col: Collection = db.db.groups

    def upsert(self, group: dict) -> None:
        """插入或更新群聊信息"""
        group["updated_at"] = datetime.now(tz=timezone.utc)
        self._col.update_one(
            {"_id": group.get("_id", group.get("group_name"))},
            {"$set": group, "$setOnInsert": {"first_seen": datetime.now(tz=timezone.utc)}},
            upsert=True,
        )

    def get_by_name(self, group_name: str) -> Optional[dict]:
        """按群名查找"""
        return self._col.find_one({"group_name": group_name})

    def get_all(self) -> list[dict]:
        """获取所有群聊"""
        return list(self._col.find())

    def update_member_count(self, group_name: str, member_name: str) -> None:
        """更新群成员消息计数（原子 $inc + upsert 成员）

        如果成员已存在则 $inc message_count，否则 $push 新成员。
        """
        now = datetime.now(tz=timezone.utc)
        # 尝试更新已有成员
        result = self._col.update_one(
            {"group_name": group_name, "known_members.member_name": member_name},
            {
                "$inc": {"known_members.$.message_count": 1},
                "$set": {
                    "known_members.$.last_seen": now,
                    "last_active": now,
                    "updated_at": now,
                },
            },
        )
        if result.modified_count == 0:
            # 成员不存在，追加
            self._col.update_one(
                {"group_name": group_name},
                {
                    "$push": {
                        "known_members": {
                            "member_name": member_name,
                            "contact_id": None,
                            "message_count": 1,
                            "first_seen": now,
                            "last_seen": now,
                        }
                    },
                    "$set": {"last_active": now, "updated_at": now},
                },
            )

    def count(self) -> int:
        return self._col.count_documents({})
