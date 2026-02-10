"""消息相关路由

POST /api/messages/send     — 发送消息
GET  /api/messages/history  — 获取消息历史
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import get_message_log_repo, get_sender
from app.core.message_sender import MessageSender
from app.db.repos.message_log_repo import MessageLogRepository
from app.models import ErrorResponse, SendMessageRequest, SendMessageResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/messages", tags=["消息"])


@router.post(
    "/send",
    summary="发送消息",
    description="向指定好友或群聊发送一条或多条消息。消息进入发送队列串行执行。",
    response_model=SendMessageResponse,
    responses={503: {"model": ErrorResponse, "description": "微信未连接"}},
)
async def send_message(
    req: SendMessageRequest,
    sender: Optional[MessageSender] = Depends(get_sender),
) -> SendMessageResponse:
    if sender is None or not sender.running:
        raise HTTPException(status_code=503, detail="微信未连接，无法发送消息")

    result = sender.send(
        chat_name=req.chat_name,
        messages=req.messages,
        at_members=req.at_members,
        at_all=req.at_all,
    )
    return SendMessageResponse(
        ok=result["ok"],
        chat_name=result["chat_name"],
        sent_count=result["sent_count"],
        elapsed_ms=result["elapsed_ms"],
        errors=result.get("errors", []),
    )


@router.get(
    "/history",
    summary="获取消息历史",
    description="从 MongoDB 消息归档中获取指定对话的历史消息（按时间倒序）。",
)
async def get_message_history(
    chat_name: str = Query(..., description="对话名称"),
    limit: int = Query(default=20, ge=1, le=200, description="返回条数"),
    skip: int = Query(default=0, ge=0, description="跳过条数"),
    repo: MessageLogRepository = Depends(get_message_log_repo),
) -> dict:
    messages = repo.get_by_chat_name(chat_name, limit=limit, skip=skip)
    # 清理 MongoDB _id 字段
    for msg in messages:
        msg.pop("_id", None)
        msg.pop("expire_at", None)
    return {"chat_name": chat_name, "messages": messages, "total": len(messages)}
