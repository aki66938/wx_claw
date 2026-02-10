"""消息轮询引擎 — 两级轮询架构

Level 1: 会话列表快照（~35ms），检测目标对话是否有新消息
Level 2: 对话内容拉取（~2-5s），获取具体消息内容（仅在 deep 模式下触发）

轮询检测到新消息后通过 EventBus 分发事件。
"""

import logging
import re
import threading
import time
from typing import Optional

from app.config import PollerConfig
from app.transport.base import MessageTransport
from app.core.event_bus import EVENT_NEW_MESSAGE, EVENT_STATUS_CHANGE, EventBus
from app.core.message_dedup import MessageDeduplicator
from app.exceptions import (
    PollerAlreadyRunningError,
    PollerNotRunningError,
    WeChatConnectionError,
)
from app.models import Message, Session

logger = logging.getLogger(__name__)


class MessagePoller:
    """消息轮询器。

    支持两种模式：
    - light: 只做 L1 快照，检测会话列表变化（不切换对话窗口）
    - deep:  L1 + L2，检测到变化后切换到对话拉取完整消息内容

    用法::

        poller = MessagePoller(transport, event_bus, config)
        poller.add_monitor("张三")
        poller.start()
        # ...
        poller.stop()
    """

    def __init__(
        self,
        transport: MessageTransport,
        event_bus: EventBus,
        config: PollerConfig,
    ) -> None:
        self._transport = transport
        self._event_bus = event_bus
        self._config = config
        self._dedup = MessageDeduplicator()

        self._monitored_chats: set[str] = set()
        self._last_snapshot: dict[str, str] = {}  # name -> last_message
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._total_detected = 0
        self._last_poll_time: Optional[float] = None
        self._last_poll_duration_ms = 0
        self._warmed_up = False

    # ------------------------------------------------------------------
    # 监控列表管理
    # ------------------------------------------------------------------

    def add_monitor(self, chat_name: str) -> None:
        """添加对话到监控列表"""
        self._monitored_chats.add(chat_name)

        # 立即建立该对话的 L1 快照基线，避免首次轮询误报
        if chat_name not in self._last_snapshot:
            try:
                snapshot = self._transport.get_chat_list_snapshot()
                for s in snapshot:
                    if s.name == chat_name:
                        self._last_snapshot[chat_name] = s.last_message
                        break
            except Exception:
                pass  # 失败时第一轮轮询会自动建立基线

        logger.info("添加监控: %s (当前监控 %d 个)", chat_name, len(self._monitored_chats))

    def remove_monitor(self, chat_name: str) -> None:
        """从监控列表移除对话"""
        self._monitored_chats.discard(chat_name)
        self._last_snapshot.pop(chat_name, None)
        logger.info("移除监控: %s (当前监控 %d 个)", chat_name, len(self._monitored_chats))

    @property
    def monitored_chats(self) -> list[str]:
        return list(self._monitored_chats)

    # ------------------------------------------------------------------
    # 启动 / 停止
    # ------------------------------------------------------------------

    def start(self) -> None:
        """启动轮询线程"""
        if self._running:
            raise PollerAlreadyRunningError("轮询器已在运行中")

        # deep 模式：首次启动时静默初始化去重缓存，避免历史消息被当作新消息
        if self._config.mode == "deep" and not self._warmed_up:
            self._warmup_dedup()

        self._running = True
        self._thread = threading.Thread(
            target=self._poll_loop, name="message-poller", daemon=True
        )
        self._thread.start()
        logger.info("轮询器已启动: mode=%s, interval=%.1fs", self._config.mode, self._config.interval)

    def stop(self) -> None:
        """停止轮询线程"""
        if not self._running:
            return
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        logger.info("轮询器已停止, 累计检测消息: %d", self._total_detected)

    @property
    def running(self) -> bool:
        return self._running

    @property
    def total_messages_detected(self) -> int:
        return self._total_detected

    @property
    def last_poll_duration_ms(self) -> int:
        return self._last_poll_duration_ms

    # ------------------------------------------------------------------
    # 去重缓存预热
    # ------------------------------------------------------------------

    def _warmup_dedup(self) -> None:
        """静默初始化：拉取当前消息标记为已知，不发布事件。

        解决 deep 模式首次启动时历史消息被当作新消息的问题。
        同时初始化 L1 快照基线。
        """
        if not self._monitored_chats:
            self._warmed_up = True
            return

        logger.info("去重缓存预热: 正在读取 %d 个对话的当前消息...", len(self._monitored_chats))

        # 初始化 L1 快照基线
        try:
            snapshot = self._transport.get_chat_list_snapshot()
            for s in snapshot:
                if s.name in self._monitored_chats:
                    self._last_snapshot[s.name] = s.last_message
        except Exception as e:
            logger.warning("预热 L1 快照失败: %s", e)

        # 初始化 L2 去重缓存
        for chat_name in list(self._monitored_chats):
            try:
                messages = self._transport.pull_messages(chat_name, count=10)
                for msg in messages:
                    self._dedup.mark_known(msg.id)
                logger.info("预热完成: %s (%d 条标记为已知)", chat_name, len(messages))
            except Exception as e:
                logger.warning("预热失败: %s -> %s", chat_name, e)

        self._warmed_up = True
        logger.info("去重缓存预热完成, 缓存大小: %d", self._dedup.cache_size)

    # ------------------------------------------------------------------
    # 轮询主循环
    # ------------------------------------------------------------------

    def _poll_loop(self) -> None:
        """轮询主循环（含自动重连）"""
        logger.debug("轮询线程启动")
        consecutive_errors = 0
        _RECONNECT_THRESHOLD = 3  # 连续失败 N 次后触发重连

        while self._running:
            try:
                self._poll_cycle()
                consecutive_errors = 0
            except (WeChatConnectionError, OSError) as e:
                consecutive_errors += 1
                logger.warning("轮询连接异常 (%d/%d): %s", consecutive_errors, _RECONNECT_THRESHOLD, e)
                if consecutive_errors >= _RECONNECT_THRESHOLD:
                    self._handle_reconnect()
                    consecutive_errors = 0
            except Exception as e:
                consecutive_errors += 1
                logger.error("轮询周期异常 (%d): %s", consecutive_errors, e, exc_info=True)
                if consecutive_errors >= _RECONNECT_THRESHOLD:
                    self._handle_reconnect()
                    consecutive_errors = 0
            time.sleep(self._config.interval)
        logger.debug("轮询线程退出")

    def _handle_reconnect(self) -> None:
        """尝试重连微信，发布状态变更事件"""
        self._event_bus.publish(EVENT_STATUS_CHANGE, {
            "status": "disconnected",
            "reason": "连续轮询失败，尝试重连",
        })
        ok = self._transport.reconnect(max_attempts=5, base_delay=2.0)
        if ok:
            self._event_bus.publish(EVENT_STATUS_CHANGE, {
                "status": "connected",
                "reason": "微信重连成功",
            })
        else:
            self._event_bus.publish(EVENT_STATUS_CHANGE, {
                "status": "disconnected",
                "reason": "微信重连失败，等待下一轮重试",
            })

    def _poll_cycle(self) -> None:
        """单次轮询周期"""
        if not self._monitored_chats:
            return

        start = time.time()

        # --- Level 1: 会话列表快照 ---
        snapshot = self._transport.get_chat_list_snapshot()
        snapshot_map = {s.name: s.last_message for s in snapshot}

        # 检测变化（归一化后比较，忽略未读数/时间戳等易变部分）
        changed_chats: list[str] = []
        for chat_name in self._monitored_chats:
            current_msg = snapshot_map.get(chat_name, "")
            previous_msg = self._last_snapshot.get(chat_name, "")
            if current_msg and self._normalize_summary(current_msg) != self._normalize_summary(previous_msg):
                changed_chats.append(chat_name)

        # 更新快照
        for chat_name in self._monitored_chats:
            if chat_name in snapshot_map:
                self._last_snapshot[chat_name] = snapshot_map[chat_name]

        elapsed = time.time() - start
        self._last_poll_time = time.time()
        self._last_poll_duration_ms = int(elapsed * 1000)

        if not changed_chats:
            return

        # --- Level 2: 深度拉取（仅 deep 模式） ---
        if self._config.mode == "deep":
            for chat_name in changed_chats:
                self._deep_pull(chat_name)
        else:
            # light 模式：用快照信息构造简要消息事件
            for chat_name in changed_chats:
                summary = snapshot_map.get(chat_name, "")
                sender, content = self._parse_summary(chat_name, summary)
                self._total_detected += 1
                self._event_bus.publish(EVENT_NEW_MESSAGE, {
                    "chat_name": chat_name,
                    "summary": summary,
                    "sender_name": sender,
                    "content": content,
                    "mode": "light",
                })
                if sender:
                    logger.info("新消息: %s | %s | %s", chat_name, sender, content)
                else:
                    logger.info("新消息: %s | %s", chat_name, content)

    @staticmethod
    def _normalize_summary(raw: str) -> str:
        """去掉快照中的易变部分（未读数、时间戳），用于比较是否有新消息。"""
        text = raw
        text = re.sub(r'\[\d+条\]\s*', '', text)       # [1条] [3条]
        text = re.sub(r'\d{1,2}:\d{2}', '', text)       # 16:43
        text = re.sub(r'消息免打扰', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    @staticmethod
    def _parse_summary(chat_name: str, raw: str) -> tuple[str, str]:
        """从快照文本中提取 (sender, content)。

        快照格式示例（群聊）::

            iPad研究群
            [1条]
            伯爵: 真滴嘛
            16:43
            消息免打扰

        私聊则没有 "sender: " 前缀。
        """
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
        # 过滤掉: 群名本身、未读数、时间戳、消息免打扰
        filtered: list[str] = []
        for line in lines:
            if line == chat_name:
                continue
            if re.fullmatch(r'\[\d+条\]', line):
                continue
            if re.fullmatch(r'\d{1,2}:\d{2}', line):
                continue
            if line == '消息免打扰':
                continue
            filtered.append(line)

        if not filtered:
            return ("", raw.replace('\n', ' ').strip())

        msg_line = filtered[0]
        # 去掉行内的 [N条] 前缀（有时未读数和发送者在同一行）
        msg_line = re.sub(r'^\[\d+条\]\s*', '', msg_line)
        # 群聊格式: "发送者: 消息内容"
        m = re.match(r'^(.+?):\s+(.+)$', msg_line)
        if m:
            return (m.group(1), m.group(2))
        return ("", msg_line)

    def _deep_pull(self, chat_name: str) -> None:
        """深度拉取：切换到对话窗口读取完整消息内容"""
        try:
            messages = self._transport.pull_messages(chat_name, count=5)
            new_messages = [m for m in messages if self._dedup.is_new(m.id)]
            for msg in new_messages:
                self._total_detected += 1
                self._event_bus.publish(EVENT_NEW_MESSAGE, msg)
                sender = getattr(msg, 'sender_name', '') or ''
                if sender:
                    logger.info("新消息: %s | %s | %s", msg.chat_name, sender, msg.content)
                else:
                    logger.info("新消息: %s | %s", msg.chat_name, msg.content)
        except Exception as e:
            logger.error("深度拉取失败: chat=%s, error=%s", chat_name, e, exc_info=True)
