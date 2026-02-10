"""消息传输层抽象接口

定义 core/ 层所依赖的全部能力契约。
任何微信操控方案（pywechat UI 自动化、hook、HTTP API 等）
只需实现此接口即可无缝接入 wx_claw。

设计原则：
  - 接口方法只描述「做什么」，不描述「怎么做」
  - 返回值使用 app.models 中的标准模型，不暴露底层细节
  - 所有方法必须是同步的（适配器内部可自行管理线程）
"""

from abc import ABC, abstractmethod
from typing import Optional

from app.models import Message, Session


class MessageTransport(ABC):
    """消息传输抽象接口 — core/ 层的唯一依赖。

    生命周期::

        transport = SomeAdapter(config)
        transport.connect()        # 建立连接
        ...                        # 使用各种方法
        transport.disconnect()     # 断开连接

    适配器实现清单：
      - PyWeChatAdapter  — pywechat UI 自动化（当前）
      - HookAdapter      — 微信 hook 方案（未来）
      - ApiAdapter       — 第三方 HTTP API（未来）
    """

    # ------------------------------------------------------------------
    # 连接管理
    # ------------------------------------------------------------------

    @abstractmethod
    def connect(self) -> None:
        """建立与微信的连接。

        Raises:
            WeChatNotRunningError: 微信进程未运行。
            WeChatConnectionError: 连接失败。
        """

    @abstractmethod
    def disconnect(self) -> None:
        """断开连接，释放资源（不关闭微信本身）。"""

    @abstractmethod
    def reconnect(self, max_attempts: int = 5, base_delay: float = 2.0) -> bool:
        """尝试重新连接，使用指数退避。

        Returns:
            True 表示重连成功。
        """

    @property
    @abstractmethod
    def connected(self) -> bool:
        """当前是否已连接。"""

    @property
    @abstractmethod
    def uptime_seconds(self) -> float:
        """连接持续时间（秒）。"""

    # ------------------------------------------------------------------
    # 消息发送
    # ------------------------------------------------------------------

    @abstractmethod
    def send_message(
        self,
        chat_name: str,
        messages: list[str],
        at_members: list[str] | None = None,
        at_all: bool = False,
    ) -> dict:
        """向指定对话发送消息。

        Args:
            chat_name: 目标对话名称（好友昵称或群名）。
            messages: 消息内容列表，按顺序发送。
            at_members: 群聊中需要 @ 的成员昵称。
            at_all: 是否 @所有人。

        Returns:
            {"sent_count": int, "errors": list[str], "elapsed_ms": int}

        Raises:
            NoSuchFriendError: 找不到目标对话。
            SendMessageError: 发送失败。
        """

    # ------------------------------------------------------------------
    # 消息接收
    # ------------------------------------------------------------------

    @abstractmethod
    def get_chat_list_snapshot(self) -> list[Session]:
        """获取当前会话列表快照（L1 轻量轮询用）。

        Returns:
            Session 列表，包含会话名称和最后消息摘要。
        """

    @abstractmethod
    def pull_messages(self, chat_name: str, count: int = 10) -> list[Message]:
        """拉取指定对话的最近 N 条消息（L2 深度拉取用）。

        Args:
            chat_name: 对话名称。
            count: 拉取条数。

        Returns:
            Message 列表（时间正序）。
        """

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------

    @abstractmethod
    def is_wechat_running(self) -> bool:
        """检查微信进程是否运行。"""

    @property
    def current_dialog(self) -> Optional[str]:
        """当前打开的对话名称（部分适配器可能不支持）。"""
        return None

    # ------------------------------------------------------------------
    # 能力声明（适配器覆盖以声明自身能力）
    # ------------------------------------------------------------------

    @property
    def capabilities(self) -> dict[str, bool]:
        """适配器能力声明。

        core/ 层可据此决定功能降级策略。

        Returns:
            {
                "send_text": True/False,
                "send_file": True/False,
                "send_image": True/False,
                "receive_text": True/False,
                "receive_image": True/False,
                "receive_file": True/False,
                "snapshot_polling": True/False,  # L1 快照轮询
                "deep_pull": True/False,         # L2 深度拉取
            }
        """
        return {
            "send_text": False,
            "send_file": False,
            "send_image": False,
            "receive_text": False,
            "receive_image": False,
            "receive_file": False,
            "snapshot_polling": False,
            "deep_pull": False,
        }
