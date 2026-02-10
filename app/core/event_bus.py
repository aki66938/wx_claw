"""事件发布/订阅总线

解耦消息检测与消息分发。EventBus 是进程内的同步事件总线，
不依赖外部消息队列（KISS 原则）。
"""

import logging
from collections import defaultdict
from typing import Any, Callable

logger = logging.getLogger(__name__)

# 事件类型常量
EVENT_NEW_MESSAGE = "new_message"
EVENT_SEND_RESULT = "send_result"
EVENT_STATUS_CHANGE = "status_change"
EVENT_ERROR = "error"


class EventBus:
    """进程内事件总线。

    用法::

        bus = EventBus()
        bus.subscribe("new_message", my_handler)
        bus.publish("new_message", message_data)
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[..., Any]]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: Callable[..., Any]) -> None:
        """订阅事件。

        Args:
            event_type: 事件类型字符串。
            handler: 回调函数，接收 (event_type, data) 两个参数。
        """
        self._subscribers[event_type].append(handler)
        logger.debug("事件订阅: %s -> %s", event_type, handler.__name__)

    def unsubscribe(self, event_type: str, handler: Callable[..., Any]) -> None:
        """取消订阅。"""
        handlers = self._subscribers.get(event_type, [])
        if handler in handlers:
            handlers.remove(handler)
            logger.debug("事件取消订阅: %s -> %s", event_type, handler.__name__)

    def publish(self, event_type: str, data: Any = None) -> None:
        """发布事件，同步调用所有订阅者。

        Args:
            event_type: 事件类型。
            data: 事件数据（任意类型）。
        """
        handlers = self._subscribers.get(event_type, [])
        if not handlers:
            return
        for handler in handlers:
            try:
                handler(event_type, data)
            except Exception as e:
                logger.error(
                    "事件处理器异常: event=%s, handler=%s, error=%s",
                    event_type, handler.__name__, e,
                    exc_info=True,
                )

    def clear(self) -> None:
        """清空所有订阅"""
        self._subscribers.clear()

    @property
    def subscriber_count(self) -> dict[str, int]:
        """返回每种事件类型的订阅者数量"""
        return {k: len(v) for k, v in self._subscribers.items() if v}
