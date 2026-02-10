"""wx_claw 程序主入口

启动方式: uv run wx_claw/main.py
"""

import asyncio
import logging
import sys
from typing import Any, Optional

import uvicorn

from app.api.websocket_handler import manager as ws_manager
from app.config import load_config
from app.transport.base import MessageTransport
from app.transport.pywechat_adapter import PyWeChatAdapter
from app.core.event_bus import (
    EVENT_ERROR,
    EVENT_NEW_MESSAGE,
    EVENT_SEND_RESULT,
    EVENT_STATUS_CHANGE,
    EventBus,
)
from app.core.bot_settings import BotSettings, BotSettingsManager
from app.core.message_poller import MessagePoller
from app.core.message_sender import MessageSender
from app.core.persistence_handler import PersistenceHandler
from app.db.database import Database
from app.server import create_app
from app.utils.logger import setup_logging

logger = logging.getLogger(__name__)


def main() -> None:
    # 1. 加载配置
    config = load_config("config.yaml")

    # 2. 连接 MongoDB（失败时降级运行，不写入 MongoDB 日志）
    db = Database(config.mongo)
    mongo_db = None
    try:
        db.connect()
        mongo_db = db.client[config.mongo.db_name]
    except Exception as e:
        print(f"[WARNING] MongoDB 连接失败，降级运行（无 MongoDB 日志）: {e}")

    # 3. 初始化日志系统（必须在其他模块之前）
    setup_logging(
        log_dir=config.log.dir,
        debug=config.log.debug,
        mongo_db=mongo_db,
    )

    logger.info("配置加载完成: server=%s:%d", config.server.host, config.server.port)
    if mongo_db is None:
        logger.warning("MongoDB 未连接，数据持久化功能不可用")

    # 4. 初始化传输层（适配器模式，微信未运行时降级）
    transport: Optional[MessageTransport] = None
    try:
        transport = PyWeChatAdapter(config.wechat)
        transport.connect()
    except Exception as e:
        logger.warning("微信连接失败，Bot 功能不可用: %s", e)

    # 5. 初始化 core 层（依赖注入 — 只依赖 MessageTransport 接口）
    event_bus = EventBus()
    sender: Optional[MessageSender] = None
    poller: Optional[MessagePoller] = None
    if transport is not None and transport.connected:
        sender = MessageSender(transport, event_bus, config.sender)
        poller = MessagePoller(transport, event_bus, config.poller)

    # 6. 持久化处理器（EventBus → MongoDB）
    if db.is_connected():
        persistence = PersistenceHandler(db)
        persistence.register(event_bus)

    # 7. 机器人运行时设置（热更新）
    bot_settings_mgr = BotSettingsManager("bot_settings.yaml")

    def _sync_monitors(old: BotSettings, new: BotSettings) -> None:
        """设置变更时同步监控列表"""
        if poller is None:
            return
        old_set = set(old.monitor)
        new_set = set(new.monitor)
        for name in new_set - old_set:
            poller.add_monitor(name)
        for name in old_set - new_set:
            poller.remove_monitor(name)

    bot_settings_mgr.on_change(_sync_monitors)

    # 8. EventBus → WebSocket 桥接
    _loop: Optional[asyncio.AbstractEventLoop] = None

    def _ws_bridge(event_type: str, data: Any) -> None:
        """同步回调 → 异步 WebSocket 广播"""
        if _loop is None or _loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            ws_manager.broadcast(event_type, data), _loop
        )

    # 9. 创建 FastAPI 应用
    def on_startup() -> None:
        nonlocal _loop
        _loop = asyncio.get_event_loop()

        # 订阅所有事件 → WebSocket 广播
        for evt in (EVENT_NEW_MESSAGE, EVENT_SEND_RESULT, EVENT_STATUS_CHANGE, EVENT_ERROR):
            event_bus.subscribe(evt, _ws_bridge)

        if sender is not None:
            sender.start()
        if poller is not None:
            poller.start()
            # 从 bot_settings.yaml 加载初始监控列表
            for name in bot_settings_mgr.current.monitor:
                poller.add_monitor(name)

        bot_settings_mgr.start()
        logger.info("wx_claw started on http://%s:%d", config.server.host, config.server.port)
        logger.info("Swagger docs: http://%s:%d/docs", config.server.host, config.server.port)

    def on_shutdown() -> None:
        bot_settings_mgr.stop()
        if poller is not None:
            poller.stop()
        if sender is not None:
            sender.stop()
        if transport is not None:
            transport.disconnect()
        db.close()
        logger.info("wx_claw 已停止")

    app = create_app(on_startup=on_startup, on_shutdown=on_shutdown)

    # 10. 注入服务到 app.state（供路由依赖注入使用）
    app.state.db = db
    app.state.transport = transport
    app.state.event_bus = event_bus
    app.state.sender = sender
    app.state.poller = poller

    # 11. 启动 uvicorn
    uvicorn.run(
        app,
        host=config.server.host,
        port=config.server.port,
        log_level="warning",  # uvicorn 自身日志级别，业务日志由 wx_claw logger 管理
    )


if __name__ == "__main__":
    main()
