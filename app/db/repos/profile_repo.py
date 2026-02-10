"""画像数据访问层

操作 user_profiles 和 group_profiles 集合。
所有统计更新使用 $inc 原子操作，避免 read-modify-write。
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from pymongo.collection import Collection

from app.db.database import Database

logger = logging.getLogger(__name__)


class ProfileRepository:
    """用户画像 + 群画像 CRUD"""

    def __init__(self, db: Database) -> None:
        self._user_col: Collection = db.db.user_profiles
        self._group_col: Collection = db.db.group_profiles

    # ------------------------------------------------------------------
    # 用户画像
    # ------------------------------------------------------------------

    def get_user_profile(self, contact_id: str) -> Optional[dict]:
        """获取用户画像"""
        return self._user_col.find_one({"_id": contact_id})

    def update_user_stats(
        self,
        contact_id: str,
        message_type: str,
        hour: int,
        is_self: bool = False,
        group_name: Optional[str] = None,
    ) -> None:
        """更新用户统计（每条消息时调用，原子操作）"""
        now = datetime.now(tz=timezone.utc)
        inc_fields: dict = {
            f"message_type_counts.{message_type}": 1,
            f"active_hours.{hour}": 1,
        }
        if is_self:
            inc_fields["total_messages_sent"] = 1
        else:
            inc_fields["total_messages_received"] = 1

        update: dict = {
            "$inc": inc_fields,
            "$set": {"last_interaction": now, "updated_at": now},
            "$setOnInsert": {"first_interaction": now},
        }

        if group_name:
            update["$addToSet"] = {"groups_participated": group_name}
            update["$inc"][f"group_message_counts.{group_name}"] = 1

        self._user_col.update_one({"_id": contact_id}, update, upsert=True)

    def get_all_user_profiles(self) -> list[dict]:
        return list(self._user_col.find())

    # ------------------------------------------------------------------
    # 群画像
    # ------------------------------------------------------------------

    def get_group_profile(self, group_id: str) -> Optional[dict]:
        """获取群画像"""
        return self._group_col.find_one({"_id": group_id})

    def update_group_stats(self, group_id: str, sender: str, hour: int) -> None:
        """更新群统计（每条群消息时调用，原子操作）"""
        now = datetime.now(tz=timezone.utc)
        today = now.strftime("%Y-%m-%d")
        self._group_col.update_one(
            {"_id": group_id},
            {
                "$inc": {
                    "total_messages": 1,
                    f"active_members.{sender}": 1,
                    f"daily_message_counts.{today}": 1,
                    f"peak_hours.{hour}": 1,
                },
                "$set": {"updated_at": now},
            },
            upsert=True,
        )

    def get_all_group_profiles(self) -> list[dict]:
        return list(self._group_col.find())
