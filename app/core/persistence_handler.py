"""事件持久化处理器

订阅 EventBus 事件，将新消息写入 MongoDB（message_logs、conversations、profiles）。
"""

import logging
from datetime import datetime, timezone
from typing import Any

from app.core.event_bus import EVENT_NEW_MESSAGE, EVENT_SEND_RESULT, EventBus
from app.db.database import Database
from app.db.repos.conversation_repo import ConversationRepository
from app.db.repos.message_log_repo import MessageLogRepository
from app.db.repos.profile_repo import ProfileRepository

logger = logging.getLogger(__name__)


class PersistenceHandler:
    """将 EventBus 事件持久化到 MongoDB。

    在 main.py 中实例化并注册到 EventBus。
    """

    def __init__(self, db: Database) -> None:
        self._msg_repo = MessageLogRepository(db)
        self._conv_repo = ConversationRepository(db)
        self._profile_repo = ProfileRepository(db)

    def register(self, event_bus: EventBus) -> None:
        """注册所有事件处理器"""
        event_bus.subscribe(EVENT_NEW_MESSAGE, self._on_new_message)
        event_bus.subscribe(EVENT_SEND_RESULT, self._on_send_result)
        logger.info("持久化处理器已注册")

    def _on_new_message(self, event_type: str, data: Any) -> None:
        """处理新消息事件 → 写入 message_logs + 更新 conversation + 更新 profile"""
        try:
            now = datetime.now(tz=timezone.utc)

            if isinstance(data, dict):
                chat_name = data.get("chat_name", "")
                content = data.get("summary", data.get("content", ""))
                mode = data.get("mode", "unknown")
                message_type = data.get("message_type", "text")
                sender_name = data.get("sender_name")
                is_self = data.get("is_self", False)
            else:
                # Message model object
                chat_name = getattr(data, "chat_name", "")
                content = getattr(data, "content", "")
                mode = "deep"
                message_type = getattr(data, "message_type", "text")
                if hasattr(message_type, "value"):
                    message_type = message_type.value
                sender_name = getattr(data, "sender_name", None)
                is_self = getattr(data, "is_self", False)

            # 1. 写入 message_logs
            self._msg_repo.insert({
                "chat_name": chat_name,
                "conversation_id": f"conv_{chat_name}",
                "content": content,
                "message_type": message_type,
                "sender_name": sender_name,
                "is_self": is_self,
                "timestamp": now,
                "detected_at": now,
            })

            # 2. 更新 conversation 最后消息
            self._conv_repo.upsert({
                "chat_name": chat_name,
                "chat_type": "private",
                "last_message_preview": content[:100] if content else "",
                "last_message_time": now,
                "status": "active",
            })

            # 3. 更新 profile 统计
            hour = now.hour
            self._profile_repo.update_user_stats(
                contact_id=chat_name,
                message_type=message_type,
                hour=hour,
                is_self=is_self,
            )

            logger.debug("消息已持久化: chat=%s, content=%.30s", chat_name, content)

        except Exception as e:
            logger.error("消息持久化失败: %s", e, exc_info=True)

    def _on_send_result(self, event_type: str, data: Any) -> None:
        """处理发送结果事件 → 记录发送日志"""
        try:
            if isinstance(data, dict):
                chat_name = data.get("chat_name", "")
                ok = data.get("ok", False)
                sent_count = data.get("sent_count", 0)
                logger.debug("发送结果已记录: chat=%s, ok=%s, count=%d", chat_name, ok, sent_count)
        except Exception as e:
            logger.error("发送结果持久化失败: %s", e, exc_info=True)
