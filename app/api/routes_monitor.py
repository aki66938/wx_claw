"""监听控制路由

POST /api/monitor/start  — 启动消息监控
POST /api/monitor/stop   — 停止消息监控
GET  /api/monitor/status — 轮询器状态
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_poller
from app.core.message_poller import MessagePoller
from app.models import ErrorResponse, MonitorRequest, MonitorResponse, PollerStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/monitor", tags=["监控"])


@router.post(
    "/start",
    summary="启动消息监控",
    description="将指定对话加入监控列表，轮询器会自动检测这些对话的新消息。",
    response_model=MonitorResponse,
    responses={503: {"model": ErrorResponse, "description": "微信未连接"}},
)
async def start_monitor(
    req: MonitorRequest,
    poller: Optional[MessagePoller] = Depends(get_poller),
) -> MonitorResponse:
    if poller is None:
        raise HTTPException(status_code=503, detail="微信未连接，无法启动监控")

    for name in req.chat_names:
        poller.add_monitor(name)

    if not poller.running:
        poller.start()

    return MonitorResponse(ok=True, monitoring=poller.monitored_chats)


@router.post(
    "/stop",
    summary="停止消息监控",
    description="将指定对话从监控列表移除。如果监控列表为空，轮询器继续运行但不做任何事。",
    response_model=MonitorResponse,
    responses={503: {"model": ErrorResponse, "description": "微信未连接"}},
)
async def stop_monitor(
    req: MonitorRequest,
    poller: Optional[MessagePoller] = Depends(get_poller),
) -> MonitorResponse:
    if poller is None:
        raise HTTPException(status_code=503, detail="微信未连接")

    for name in req.chat_names:
        poller.remove_monitor(name)

    return MonitorResponse(ok=True, monitoring=poller.monitored_chats)


@router.get(
    "/status",
    summary="轮询器状态",
    description="返回轮询器的运行状态、监控列表和统计信息。",
    response_model=PollerStatus,
)
async def get_monitor_status(
    poller: Optional[MessagePoller] = Depends(get_poller),
) -> PollerStatus:
    if poller is None:
        return PollerStatus(
            running=False,
            poll_interval=0,
            monitored_chats=[],
            total_messages_detected=0,
        )

    return PollerStatus(
        running=poller.running,
        poll_interval=poller._config.interval,
        monitored_chats=poller.monitored_chats,
        total_messages_detected=poller.total_messages_detected,
        last_poll_time=None,
        last_poll_duration_ms=poller.last_poll_duration_ms,
    )
