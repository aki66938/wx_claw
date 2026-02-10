"""WebSocket 事件推送

WS /ws — 客户端连接后实时接收 new_message / send_result / status_change 事件。
"""

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter(tags=["WebSocket"])


class ConnectionManager:
    """管理所有 WebSocket 连接"""

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.append(ws)
        logger.info("WebSocket 客户端已连接, 当前连接数: %d", len(self._connections))

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._connections:
            self._connections.remove(ws)
        logger.info("WebSocket 客户端已断开, 当前连接数: %d", len(self._connections))

    async def broadcast(self, event_type: str, data: Any) -> None:
        """向所有连接的客户端广播事件"""
        payload = json.dumps({"event": event_type, "data": data}, default=str, ensure_ascii=False)
        disconnected: list[WebSocket] = []
        for ws in self._connections:
            try:
                await ws.send_text(payload)
            except Exception:
                disconnected.append(ws)
        for ws in disconnected:
            self.disconnect(ws)

    @property
    def connection_count(self) -> int:
        return len(self._connections)


# 全局单例
manager = ConnectionManager()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await manager.connect(ws)
    try:
        while True:
            data = await ws.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action")
                if action == "ping":
                    await ws.send_text(json.dumps({"event": "pong"}))
                elif action == "send":
                    # 通过 WS 发送消息 — 转发到 sender（如果可用）
                    sender = getattr(ws.app.state, "sender", None)
                    if sender is not None and sender.running:
                        send_data = msg.get("data", {})
                        future = sender.send_async(
                            chat_name=send_data.get("chat_name", ""),
                            messages=send_data.get("messages", []),
                        )
                        # 异步等待结果并推送
                        import asyncio
                        result = await asyncio.get_event_loop().run_in_executor(None, future.result)
                        await ws.send_text(json.dumps({"event": "send_result", "data": result}, default=str))
                    else:
                        await ws.send_text(json.dumps({"event": "error", "data": {"message": "微信未连接"}}))
            except json.JSONDecodeError:
                await ws.send_text(json.dumps({"event": "error", "data": {"message": "无效的 JSON 格式"}}))
    except WebSocketDisconnect:
        manager.disconnect(ws)
