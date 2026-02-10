"""消息去重器

基于 runtime_id 的指纹去重，防止同一条消息被重复推送。
使用 OrderedDict 实现 LRU 淘汰。
"""

import logging
from collections import OrderedDict
from datetime import datetime

logger = logging.getLogger(__name__)

_DEFAULT_MAX_CACHE = 2000


class MessageDeduplicator:
    """消息去重器。

    基于 pywechat 的 element_info.runtime_id 作为消息指纹。
    runtime_id 在 UI 元素存在期间唯一。

    用法::

        dedup = MessageDeduplicator()
        if dedup.is_new(msg.id):
            # 处理新消息
            ...
    """

    def __init__(self, max_cache_size: int = _DEFAULT_MAX_CACHE) -> None:
        self._known_ids: OrderedDict[str, datetime] = OrderedDict()
        self._max_cache_size = max_cache_size

    def is_new(self, message_id: str) -> bool:
        """判断消息是否是新消息。

        Args:
            message_id: 消息唯一标识（runtime_id 字符串）。

        Returns:
            True 表示新消息，False 表示已知消息。
        """
        if message_id in self._known_ids:
            return False
        self._known_ids[message_id] = datetime.now()
        # 超过缓存上限时淘汰最早的
        while len(self._known_ids) > self._max_cache_size:
            self._known_ids.popitem(last=False)
        return True

    def mark_known(self, message_id: str) -> None:
        """手动标记消息为已知（不触发淘汰）。"""
        self._known_ids[message_id] = datetime.now()

    def clear(self) -> None:
        """清空去重缓存"""
        self._known_ids.clear()
        logger.debug("去重缓存已清空")

    @property
    def cache_size(self) -> int:
        return len(self._known_ids)
