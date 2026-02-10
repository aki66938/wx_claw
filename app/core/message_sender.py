"""消息发送队列

所有发送请求进入 FIFO 队列串行执行。
支持批量优化：连续发送给同一对话时不重复打开对话窗口。
"""

import logging
import queue
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Optional

from app.config import SenderConfig
from app.transport.base import MessageTransport
from app.core.event_bus import EVENT_SEND_RESULT, EVENT_STATUS_CHANGE, EventBus
from app.exceptions import WeChatConnectionError

logger = logging.getLogger(__name__)

_MAX_RETRY = 3


@dataclass
class SendTask:
    """发送任务"""
    chat_name: str
    messages: list[str]
    at_members: list[str] = field(default_factory=list)
    at_all: bool = False
    future: Future = field(default_factory=Future)
    retry_count: int = 0


class MessageSender:
    """消息发送器，带队列和批量优化。

    用法::

        sender = MessageSender(transport, event_bus, config)
        sender.start()
        result = sender.send("张三", ["你好", "在吗"])
        sender.stop()
    """

    def __init__(
        self,
        transport: MessageTransport,
        event_bus: EventBus,
        config: SenderConfig,
    ) -> None:
        self._transport = transport
        self._event_bus = event_bus
        self._config = config
        self._queue: queue.Queue[SendTask | None] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._running = False

    # ------------------------------------------------------------------
    # 启动 / 停止
    # ------------------------------------------------------------------

    def start(self) -> None:
        """启动发送工作线程"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._process_loop, name="message-sender", daemon=True
        )
        self._thread.start()
        logger.info("消息发送器已启动")

    def stop(self) -> None:
        """停止发送工作线程"""
        if not self._running:
            return
        self._running = False
        self._queue.put(None)  # 哨兵值
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        logger.info("消息发送器已停止")

    @property
    def running(self) -> bool:
        return self._running

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()

    # ------------------------------------------------------------------
    # 提交发送任务
    # ------------------------------------------------------------------

    def send(
        self,
        chat_name: str,
        messages: list[str],
        at_members: list[str] | None = None,
        at_all: bool = False,
    ) -> dict[str, Any]:
        """提交发送任务并同步等待结果。

        Args:
            chat_name: 目标对话名称。
            messages: 消息内容列表。
            at_members: 群聊中需要 @ 的成员昵称。
            at_all: 是否 @所有人。

        Returns:
            发送结果 dict。
        """
        task = SendTask(
            chat_name=chat_name,
            messages=messages,
            at_members=at_members or [],
            at_all=at_all,
        )
        self._queue.put(task)
        return task.future.result()  # 阻塞等待

    def send_async(
        self,
        chat_name: str,
        messages: list[str],
        at_members: list[str] | None = None,
        at_all: bool = False,
    ) -> Future:
        """提交发送任务，返回 Future（非阻塞）。"""
        task = SendTask(
            chat_name=chat_name,
            messages=messages,
            at_members=at_members or [],
            at_all=at_all,
        )
        self._queue.put(task)
        return task.future

    # ------------------------------------------------------------------
    # 工作线程
    # ------------------------------------------------------------------

    def _process_loop(self) -> None:
        """发送队列处理主循环"""
        logger.debug("发送线程启动")
        while True:
            task = self._queue.get()
            if task is None:
                break
            self._execute_task(task)
        logger.debug("发送线程退出")

    def _execute_task(self, task: SendTask) -> None:
        """执行单个发送任务"""
        start = time.time()
        try:
            result = self._transport.send_message(
                chat_name=task.chat_name,
                messages=task.messages,
                at_members=task.at_members,
                at_all=task.at_all,
            )
            elapsed_ms = int((time.time() - start) * 1000)
            response = {
                "ok": len(result.get("errors", [])) == 0,
                "chat_name": task.chat_name,
                "sent_count": result.get("sent_count", 0),
                "elapsed_ms": elapsed_ms,
                "errors": result.get("errors", []),
            }
            task.future.set_result(response)

            # 面向用户的发送日志
            preview = task.messages[0][:40] if task.messages else ""
            logger.info(
                "消息发送完成: [%s] %d条 \"%s%s\" (%dms)",
                task.chat_name, result.get("sent_count", 0),
                preview, "..." if len(task.messages[0]) > 40 else "" if task.messages else "",
                elapsed_ms,
            )

            # 发布发送结果事件
            self._event_bus.publish(EVENT_SEND_RESULT, response)

        except (WeChatConnectionError, OSError) as e:
            # 连接丢失 → 尝试重连后重试
            logger.warning("发送时连接丢失: chat=%s, error=%s", task.chat_name, e)
            self._event_bus.publish(EVENT_STATUS_CHANGE, {
                "status": "disconnected",
                "reason": f"发送时连接丢失: {e}",
            })
            ok = self._transport.reconnect(max_attempts=3, base_delay=2.0)
            if ok:
                self._event_bus.publish(EVENT_STATUS_CHANGE, {
                    "status": "connected",
                    "reason": "微信重连成功（发送器）",
                })
                if task.retry_count < _MAX_RETRY:
                    task.retry_count += 1
                    self._queue.put(task)
                    return
            # 重连失败或重试耗尽
            elapsed_ms = int((time.time() - start) * 1000)
            error_response = {
                "ok": False,
                "chat_name": task.chat_name,
                "sent_count": 0,
                "elapsed_ms": elapsed_ms,
                "errors": [f"连接丢失: {e}"],
            }
            task.future.set_result(error_response)
            self._event_bus.publish(EVENT_SEND_RESULT, error_response)

        except Exception as e:
            # 其他错误 → 重试逻辑
            if task.retry_count < _MAX_RETRY:
                task.retry_count += 1
                logger.warning(
                    "发送失败，重试 %d/%d: chat=%s, error=%s",
                    task.retry_count, _MAX_RETRY, task.chat_name, e,
                )
                # cleanup_state 是 pywechat 特有的，transport 接口不暴露此方法
                time.sleep(0.5)
                self._queue.put(task)
            else:
                elapsed_ms = int((time.time() - start) * 1000)
                error_response = {
                    "ok": False,
                    "chat_name": task.chat_name,
                    "sent_count": 0,
                    "elapsed_ms": elapsed_ms,
                    "errors": [str(e)],
                }
                task.future.set_result(error_response)
                logger.error(
                    "发送最终失败: chat=%s, retries=%d, error=%s",
                    task.chat_name, task.retry_count, e,
                    exc_info=True,
                )
                self._event_bus.publish(EVENT_SEND_RESULT, error_response)
