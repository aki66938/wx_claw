"""wx_claw 所有自定义异常

异常只在此处定义一次（DRY），其他模块 import 使用。
"""


class WxClawError(Exception):
    """wx_claw 基础异常，所有自定义异常的父类"""


# ---------------------------------------------------------------------------
# 微信操控相关
# ---------------------------------------------------------------------------

class WeChatNotRunningError(WxClawError):
    """微信进程未运行"""


class WeChatConnectionError(WxClawError):
    """无法连接微信主窗口"""


class WeChatOperationError(WxClawError):
    """微信 GUI 操作失败（通用）"""


class DialogNotFoundError(WxClawError):
    """找不到指定的对话窗口"""


class NoSuchFriendError(WxClawError):
    """找不到指定的好友"""


class SendMessageError(WxClawError):
    """消息发送失败"""


class OperationQueueFullError(WxClawError):
    """操作队列已满，拒绝新操作"""


# ---------------------------------------------------------------------------
# 轮询相关
# ---------------------------------------------------------------------------

class PollerAlreadyRunningError(WxClawError):
    """轮询器已在运行中，不可重复启动"""


class PollerNotRunningError(WxClawError):
    """轮询器未运行"""


# ---------------------------------------------------------------------------
# 数据库相关
# ---------------------------------------------------------------------------

class DatabaseConnectionError(WxClawError):
    """MongoDB 连接失败"""


class DatabaseOperationError(WxClawError):
    """MongoDB 操作失败"""


# ---------------------------------------------------------------------------
# 配置相关
# ---------------------------------------------------------------------------

class ConfigError(WxClawError):
    """配置加载或校验失败"""
