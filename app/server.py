"""FastAPI 应用 + 生命周期 + Swagger 配置

职责：创建 FastAPI 实例、注册路由、管理 startup/shutdown 事件。
不含业务逻辑。
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI

from app import __version__
from app.api.routes_contacts import router as contacts_router
from app.api.routes_messages import router as messages_router
from app.api.routes_monitor import router as monitor_router
from app.api.routes_profiles import router as profiles_router
from app.api.routes_sessions import router as sessions_router
from app.api.routes_status import router as status_router
from app.api.websocket_handler import router as ws_router

logger = logging.getLogger(__name__)


def create_app(
    *,
    on_startup=None,
    on_shutdown=None,
) -> FastAPI:
    """创建并配置 FastAPI 应用实例。

    Args:
        on_startup: 启动时回调（可选）。
        on_shutdown: 关闭时回调（可选）。

    Returns:
        配置好的 FastAPI 实例。
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        logger.info("wx_claw 正在启动...")
        if on_startup:
            on_startup()
        yield
        logger.info("wx_claw 正在关闭...")
        if on_shutdown:
            on_shutdown()

    app = FastAPI(
        title="wx_claw API",
        description="微信机器人框架 HTTP/WebSocket API — 基于 PC 微信 UI 自动化",
        version=__version__,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # --- 注册路由 ---
    app.include_router(status_router)
    app.include_router(messages_router)
    app.include_router(sessions_router)
    app.include_router(contacts_router)
    app.include_router(profiles_router)
    app.include_router(monitor_router)
    app.include_router(ws_router)

    return app
