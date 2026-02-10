"""wx_claw 日志系统配置

提供：
- JsonFormatter: 结构化 JSON 日志格式器
- MongoHandler: 将日志写入 MongoDB app_logs 集合
- setup_logging(): 初始化日志系统，在 main.py 中调用一次
"""

import json
import logging
from datetime import datetime, timezone
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Optional

from pymongo.database import Database as MongoDatabase

_LOCAL_TZ = datetime.now(timezone.utc).astimezone().tzinfo  # 系统本地时区


# 控制台颜色代码（ANSI）
_RESET = "\033[0m"
_CYAN = "\033[36m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_RED = "\033[31m"
_BOLD = "\033[1m"
_DIM = "\033[2m"


class ConsoleFormatter(logging.Formatter):
    """控制台友好格式器 — 对收发消息事件使用醒目前缀"""

    _LEVEL_COLORS = {
        "DEBUG": _DIM,
        "INFO": "",
        "WARNING": _YELLOW,
        "ERROR": _RED,
        "CRITICAL": _RED + _BOLD,
    }

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=_LOCAL_TZ).strftime("%H:%M:%S")
        color = self._LEVEL_COLORS.get(record.levelname, "")
        msg = record.getMessage()

        # 收发消息用特殊前缀
        prefix = self._detect_prefix(record.name, msg)
        if prefix:
            line = f"{_DIM}{ts}{_RESET} {prefix} {msg}"
        else:
            level = record.levelname[0]  # I / W / E
            line = f"{_DIM}{ts}{_RESET} {color}{level}{_RESET} {_DIM}{record.name.split('.')[-1]}{_RESET} | {msg}"

        if record.exc_info and not record.exc_text:
            record.exc_text = self.formatException(record.exc_info)
        if record.exc_text:
            line += "\n" + record.exc_text
        return line

    @staticmethod
    def _detect_prefix(logger_name: str, msg: str) -> str:
        """检测是否为收发消息日志，返回醒目前缀"""
        if "新消息" in msg or "检测到变化" in msg:
            return f"{_CYAN}{_BOLD}📨 收{_RESET}"
        if "消息发送完成" in msg:
            return f"{_GREEN}{_BOLD}📤 发{_RESET}"
        if "发送失败" in msg or "发送最终失败" in msg:
            return f"{_RED}{_BOLD}❌ 发{_RESET}"
        if "重连微信" in msg or "微信重连" in msg:
            return f"{_YELLOW}{_BOLD}🔄 连{_RESET}"
        return ""


class JsonFormatter(logging.Formatter):
    """结构化 JSON 日志格式器"""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=_LOCAL_TZ
            ).isoformat(),
            "level": record.levelname,
            "module": record.name,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
            "extra": getattr(record, "extra_data", None),
            "traceback": (
                self.formatException(record.exc_info) if record.exc_info else None
            ),
        }
        return json.dumps(log_entry, ensure_ascii=False)


class MongoHandler(logging.Handler):
    """将日志写入 MongoDB app_logs 集合（只写 INFO+）"""

    def __init__(self, collection) -> None:  # type: ignore[type-arg]
        super().__init__(level=logging.INFO)
        self._collection = collection
        self._closed = False

    def emit(self, record: logging.LogRecord) -> None:
        if self._closed:
            return
        try:
            doc = {
                "timestamp": datetime.fromtimestamp(
                    record.created, tz=_LOCAL_TZ
                ),
                "level": record.levelname,
                "level_no": record.levelno,
                "module": record.name,
                "function": record.funcName,
                "line": record.lineno,
                "message": record.getMessage(),
                "extra": getattr(record, "extra_data", None),
                "traceback": (
                    self.formatException(record.exc_info)
                    if record.exc_info
                    else None
                ),
                "created_at": datetime.fromtimestamp(
                    record.created, tz=_LOCAL_TZ
                ),
            }
            self._collection.insert_one(doc)
        except Exception:
            # 静默处理（连接关闭等情况），避免 shutdown 时报错
            pass

    def close(self) -> None:
        """标记为已关闭，不再写入 MongoDB"""
        self._closed = True
        super().close()

    def formatException(self, ei) -> Optional[str]:  # type: ignore[override]
        """复用标准 Formatter 的异常格式化"""
        if ei is None:
            return None
        formatter = logging.Formatter()
        return formatter.formatException(ei)


def setup_logging(
    log_dir: str = "log",
    debug: bool = False,
    mongo_db: Optional[MongoDatabase] = None,
) -> None:
    """初始化日志系统，在 main.py 中调用一次。

    Args:
        log_dir: 日志文件目录路径。
        debug: 是否开启 DEBUG 级别日志。
        mongo_db: MongoDB 数据库实例，传入则启用 MongoDB 日志持久化。
    """
    log_path = Path(log_dir)
    log_path.mkdir(exist_ok=True)
    (log_path / "debug").mkdir(exist_ok=True)
    (log_path / "modules").mkdir(exist_ok=True)

    root = logging.getLogger("app")
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    # --- 格式器 ---
    console_fmt = ConsoleFormatter()
    json_fmt = JsonFormatter()

    # --- Handler 1: 控制台 (INFO+) ---
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(console_fmt)
    root.addHandler(console)

    # --- Handler 2: 主日志文件 (INFO+) ---
    main_file = TimedRotatingFileHandler(
        log_path / "app.log",
        when="midnight",
        backupCount=30,
        encoding="utf-8-sig",
    )
    main_file.setLevel(logging.INFO)
    main_file.setFormatter(json_fmt)
    root.addHandler(main_file)

    # --- Handler 3: 错误日志文件 (ERROR+) ---
    error_file = TimedRotatingFileHandler(
        log_path / "app.error.log",
        when="midnight",
        backupCount=30,
        encoding="utf-8-sig",
    )
    error_file.setLevel(logging.ERROR)
    error_file.setFormatter(json_fmt)
    root.addHandler(error_file)

    # --- Handler 4: 调试日志文件 (DEBUG+，仅 debug 模式) ---
    if debug:
        debug_file = TimedRotatingFileHandler(
            log_path / "debug" / "app.debug.log",
            when="midnight",
            backupCount=7,
            encoding="utf-8-sig",
        )
        debug_file.setLevel(logging.DEBUG)
        debug_file.setFormatter(json_fmt)
        root.addHandler(debug_file)

    # --- Handler 5: 模块级日志文件 ---
    module_loggers: dict[str, str] = {
        "app.controller": "controller.log",
        "app.core.message_poller": "poller.log",
        "app.core.message_sender": "sender.log",
        "app.api": "api.log",
    }
    for logger_name, filename in module_loggers.items():
        mod_handler = TimedRotatingFileHandler(
            log_path / "modules" / filename,
            when="midnight",
            backupCount=30,
            encoding="utf-8-sig",
        )
        mod_handler.setLevel(logging.INFO)
        mod_handler.setFormatter(json_fmt)
        logging.getLogger(logger_name).addHandler(mod_handler)

    # --- Handler 6: MongoDB (INFO+) ---
    if mongo_db is not None:
        mongo_handler = MongoHandler(mongo_db["app_logs"])
        root.addHandler(mongo_handler)
