"""FastAPI 依赖注入 — 从 app.state 获取服务实例

所有路由通过 Depends() 获取服务，不直接 import 全局变量。
"""

from typing import Optional

from fastapi import Depends, Request

from app.transport.base import MessageTransport
from app.core.event_bus import EventBus
from app.core.message_poller import MessagePoller
from app.core.message_sender import MessageSender
from app.db.database import Database
from app.db.repos.contact_repo import ContactRepository
from app.db.repos.conversation_repo import ConversationRepository
from app.db.repos.group_repo import GroupRepository
from app.db.repos.message_log_repo import MessageLogRepository
from app.db.repos.profile_repo import ProfileRepository


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_transport(request: Request) -> Optional[MessageTransport]:
    return getattr(request.app.state, "transport", None)


def get_event_bus(request: Request) -> EventBus:
    return request.app.state.event_bus


def get_sender(request: Request) -> Optional[MessageSender]:
    return getattr(request.app.state, "sender", None)


def get_poller(request: Request) -> Optional[MessagePoller]:
    return getattr(request.app.state, "poller", None)


def get_contact_repo(request: Request) -> ContactRepository:
    return ContactRepository(request.app.state.db)


def get_group_repo(request: Request) -> GroupRepository:
    return GroupRepository(request.app.state.db)


def get_conversation_repo(request: Request) -> ConversationRepository:
    return ConversationRepository(request.app.state.db)


def get_message_log_repo(request: Request) -> MessageLogRepository:
    return MessageLogRepository(request.app.state.db)


def get_profile_repo(request: Request) -> ProfileRepository:
    return ProfileRepository(request.app.state.db)
