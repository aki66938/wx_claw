"""机器人运行时设置管理 — 支持热更新

监控 bot_settings.yaml 文件变化，自动重载并通知相关模块。

与 config.yaml 的职责划分：
  config.yaml       → 系统级配置（端口、数据库、功能开关），需重启
  bot_settings.yaml → 用户自定义运行时行为（监控列表等），热更新
"""

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

logger = logging.getLogger(__name__)

_DEFAULT_PATH = "bot_settings.yaml"
_POLL_INTERVAL = 2.0  # 文件变化检测间隔（秒）


class BotSettings:
    """解析后的机器人设置（只读快照）"""

    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw

    @property
    def monitor(self) -> list[str]:
        """需要监控的对话名称列表"""
        val = self._raw.get("monitor", [])
        if isinstance(val, list):
            return [str(v) for v in val if v]
        return []

    @property
    def raw(self) -> dict[str, Any]:
        return dict(self._raw)


class BotSettingsManager:
    """bot_settings.yaml 热更新管理器。

    用法::

        mgr = BotSettingsManager()
        mgr.on_change(lambda old, new: print("settings changed"))
        mgr.start()  # 启动文件监控线程
        settings = mgr.current  # 获取当前设置
        mgr.stop()
    """

    def __init__(self, path: str = _DEFAULT_PATH) -> None:
        self._path = Path(path)
        self._current = BotSettings({})
        self._mtime: float = 0
        self._callbacks: list[Callable[[BotSettings, BotSettings], None]] = []
        self._running = False
        self._thread: Optional[threading.Thread] = None

        # 立即加载一次
        self._reload()

    @property
    def current(self) -> BotSettings:
        return self._current

    def on_change(self, callback: Callable[[BotSettings, BotSettings], None]) -> None:
        """注册变更回调: callback(old_settings, new_settings)"""
        self._callbacks.append(callback)

    def start(self) -> None:
        """启动文件监控线程"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._watch_loop, name="bot-settings-watcher", daemon=True
        )
        self._thread.start()
        logger.info("机器人设置监控已启动: %s", self._path)

    def stop(self) -> None:
        """停止文件监控线程"""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        logger.info("机器人设置监控已停止")

    def reload(self) -> BotSettings:
        """手动触发重载"""
        self._reload()
        return self._current

    def _watch_loop(self) -> None:
        """文件变化检测主循环"""
        while self._running:
            try:
                if self._path.exists():
                    mtime = os.path.getmtime(self._path)
                    if mtime != self._mtime:
                        self._reload()
            except Exception as e:
                logger.warning("检测设置文件变化失败: %s", e)
            time.sleep(_POLL_INTERVAL)

    def _reload(self) -> None:
        """从文件重载设置"""
        if not self._path.exists():
            logger.warning("设置文件不存在: %s，使用默认值", self._path)
            return

        try:
            with open(self._path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}

            new_settings = BotSettings(raw)
            old_settings = self._current
            self._current = new_settings
            self._mtime = os.path.getmtime(self._path)

            # 检测是否有实际变化
            if old_settings.raw != new_settings.raw:
                logger.info("机器人设置已更新: %s", self._path)
                for cb in self._callbacks:
                    try:
                        cb(old_settings, new_settings)
                    except Exception as e:
                        logger.error("设置变更回调异常: %s", e, exc_info=True)

        except Exception as e:
            logger.error("加载设置文件失败: %s", e, exc_info=True)
