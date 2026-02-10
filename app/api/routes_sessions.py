"""会话相关路由

GET /api/sessions — 获取会话列表
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_transport, get_conversation_repo
from app.transport.base import MessageTransport
from app.db.repos.conversation_repo import ConversationRepository
from app.models import SessionListResponse, Session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sessions", tags=["会话"])


@router.get(
    "",
    summary="获取会话列表",
    description="从微信实时获取当前会话列表快照，或从 MongoDB 获取已持久化的对话列表。",
    response_model=SessionListResponse,
)
async def get_sessions(
    source: str = Query(default="db", description="数据来源: live（实时快照）| db（数据库）"),
    transport: Optional[MessageTransport] = Depends(get_transport),
    repo: ConversationRepository = Depends(get_conversation_repo),
) -> SessionListResponse:
    if source == "live" and transport is not None and transport.connected:
        sessions = transport.get_chat_list_snapshot()
        return SessionListResponse(sessions=sessions, total=len(sessions))

    # 从数据库获取
    convs = repo.get_all()
    sessions = [
        Session(
            name=c.get("chat_name", ""),
            last_message=c.get("last_message_preview", ""),
            last_time=str(c.get("last_message_time", "")),
            unread_count=c.get("unread_count", 0),
        )
        for c in convs
    ]
    return SessionListResponse(sessions=sessions, total=len(sessions))
