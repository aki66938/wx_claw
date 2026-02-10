"""GUI 操作串行化队列

微信 GUI 同一时刻只能执行一个操作，所有操作必须串行化。
使用 threading + queue.Queue 实现，保证所有 pywechat 调用在同一线程中执行。
"""

import logging
import queue
import threading
from concurrent.futures import Future
from typing import Any, Callable

from app.exceptions import OperationQueueFullError

logger = logging.getLogger(__name__)

_DEFAULT_MAX_SIZE = 100


class OperationQueue:
    """操作队列，保证所有微信 GUI 操作串行执行。

    用法::

        op_queue = OperationQueue()
        op_queue.start()
        result = op_queue.submit(controller.send_message, "张三", ["你好"])
        op_queue.stop()
    """

    def __init__(self, max_size: int = _DEFAULT_MAX_SIZE) -> None:
        self._queue: queue.Queue[tuple[Callable[..., Any], tuple, dict, Future] | None] = queue.Queue(
            maxsize=max_size
        )
        self._worker_thread: threading.Thread | None = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()

    def start(self) -> None:
        """启动工作线程"""
        if self._running:
            return
        self._running = True
        self._worker_thread = threading.Thread(
            target=self._worker, name="op-queue-worker", daemon=True
        )
        self._worker_thread.start()
        logger.info("操作队列已启动")

    def stop(self, timeout: float = 5.0) -> None:
        """停止工作线程"""
        if not self._running:
            return
        self._running = False
        # 放入哨兵值唤醒 worker
        self._queue.put(None)
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=timeout)
            self._worker_thread = None
        logger.info("操作队列已停止")

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """提交操作到队列并同步等待结果。

        Args:
            fn: 要执行的函数（通常是 WeChatController 的方法）。
            *args: 位置参数。
            **kwargs: 关键字参数。

        Returns:
            fn 的返回值。

        Raises:
            OperationQueueFullError: 队列已满。
            Exception: fn 执行时抛出的任何异常。
        """
        future: Future[Any] = Future()
        try:
            self._queue.put_nowait((fn, args, kwargs, future))
        except queue.Full:
            raise OperationQueueFullError(
                f"操作队列已满（上限 {self._queue.maxsize}），请稍后重试"
            )
        return future.result()  # 阻塞等待结果

    def submit_async(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Future:
        """提交操作到队列，返回 Future（非阻塞）。

        Args:
            fn: 要执行的函数。
            *args: 位置参数。
            **kwargs: 关键字参数。

        Returns:
            Future 对象，可通过 future.result() 获取结果。

        Raises:
            OperationQueueFullError: 队列已满。
        """
        future: Future[Any] = Future()
        try:
            self._queue.put_nowait((fn, args, kwargs, future))
        except queue.Full:
            raise OperationQueueFullError(
                f"操作队列已满（上限 {self._queue.maxsize}），请稍后重试"
            )
        return future

    def _worker(self) -> None:
        """工作线程主循环：从队列取出操作并执行"""
        logger.debug("操作队列 worker 线程启动")
        while True:
            item = self._queue.get()
            if item is None:
                # 哨兵值，退出循环
                break
            fn, args, kwargs, future = item
            try:
                result = fn(*args, **kwargs)
                future.set_result(result)
            except Exception as e:
                logger.error("操作执行失败: %s(%s) -> %s", fn.__name__, args, e, exc_info=True)
                future.set_exception(e)
        logger.debug("操作队列 worker 线程退出")
