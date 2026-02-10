"""微信操控封装 — pywechat 的唯一调用点

职责：
- 封装 pywechat 底层 GUI 操作为线程安全的方法
- 状态感知：操作前检查微信窗口状态，操作后清理状态
- 错误恢复：操作失败时尝试恢复到已知状态

所有方法均在 OperationQueue 的 worker 线程中串行执行。
"""

import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.config import WeChatConfig
from app.controller.desktop_isolator import DesktopIsolator
from app.exceptions import (
    DialogNotFoundError,
    NoSuchFriendError,
    SendMessageError,
    WeChatConnectionError,
    WeChatNotRunningError,
    WeChatOperationError,
)
from app.models import ChatType, Message, MessageType, Session

logger = logging.getLogger(__name__)

# 将 pywechat 加入 sys.path（仓库根目录下的 pywechat/）
_PYWECHAT_PATH = str(Path(__file__).resolve().parents[2] / "pywechat")
if _PYWECHAT_PATH not in sys.path:
    sys.path.insert(0, _PYWECHAT_PATH)

from pyweixin.WeChatTools import Navigator, Tools  # noqa: E402
from pyweixin.WeChatAuto import Messages as PywechatMessages  # noqa: E402
from pyweixin.Config import GlobalConfig  # noqa: E402
from pyweixin.Uielements import (  # noqa: E402
    Main_window as MainWindowUI,
    SideBar as SideBarUI,
    Lists as ListsUI,
    Edits as EditsUI,
    Texts as TextsUI,
    Buttons as ButtonsUI,
)
from pyweixin.Errors import NoSuchFriendError as PywechatNoSuchFriendError  # noqa: E402
from pyweixin.Errors import NotFriendError as PywechatNotFriendError  # noqa: E402

# 实例化 UI 元素定位器
_main_window_ui = MainWindowUI()
_sidebar_ui = SideBarUI()
_lists_ui = ListsUI()
_edits_ui = EditsUI()
_texts_ui = TextsUI()
_buttons_ui = ButtonsUI()

# 会话列表 ListItem 的 automation_id 前缀
_SESSION_ITEM_PREFIX = "session_item_"

# 消息类型映射
_CLASS_TO_TYPE: dict[str, MessageType] = {
    "mmui::ChatTextItemView": MessageType.TEXT,
    "mmui::ChatItemView": MessageType.SYSTEM,
}


def _classify_message(class_name: str, text: str) -> MessageType:
    """根据 UI 控件 class_name 和文本内容判断消息类型"""
    if class_name in _CLASS_TO_TYPE:
        return _CLASS_TO_TYPE[class_name]
    if "ChatBubbleItemView" in class_name:
        if text.startswith("[链接]"):
            return MessageType.LINK
        if "文件" in text:
            return MessageType.FILE
        if "微信红包" in text:
            return MessageType.RED_PACKET
    if "ChatBubbleReferItemView" in class_name:
        if "图片" in text:
            return MessageType.IMAGE
        if "视频" in text:
            return MessageType.VIDEO
    return MessageType.UNKNOWN


class WeChatController:
    """微信操控核心，封装 pywechat 底层操作。

    所有公开方法必须通过 OperationQueue 调用以保证线程安全。
    """

    def __init__(self, config: WeChatConfig) -> None:
        self._config = config
        self._main_window = None
        self._connected = False
        self._current_dialog: Optional[str] = None
        self._start_time: Optional[float] = None
        self._isolator = DesktopIsolator()

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def current_dialog(self) -> Optional[str]:
        return self._current_dialog

    @property
    def uptime_seconds(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    # ------------------------------------------------------------------
    # 连接 / 断开
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """连接微信主窗口。

        流程：
          1. 检查微信进程是否运行
          2. 调用 Navigator.open_weixin() 获取主窗口
          3. 配置 GlobalConfig
          4. 按 ESC 清理残留状态
        """
        logger.info("正在连接微信...")
        if not Tools.is_weixin_running():
            raise WeChatNotRunningError("微信进程未运行，请先启动微信并登录")

        try:
            # 配置 pywechat 全局参数
            GlobalConfig.is_maximize = False
            GlobalConfig.close_weixin = False
            GlobalConfig.send_delay = self._config.send_delay if hasattr(self._config, "send_delay") else 0.3

            self._main_window = Navigator.open_weixin(is_maximize=False)
            self._connected = True
            self._start_time = time.time()
            self.cleanup_state()
            logger.info("微信连接成功")

            # 虚拟桌面隔离（可通过配置关闭）
            if getattr(self._config, "virtual_desktop", True):
                self._isolator.setup()
        except Exception as e:
            raise WeChatConnectionError(f"连接微信失败: {e}") from e

    def disconnect(self) -> None:
        """断开连接，清理状态（不关闭微信窗口）"""
        self._isolator.teardown()
        if self._main_window is not None:
            try:
                self.cleanup_state()
            except Exception:
                pass
        self._main_window = None
        self._connected = False
        self._current_dialog = None
        self._start_time = None
        logger.info("微信连接已断开")

    def reconnect(self, max_attempts: int = 5, base_delay: float = 2.0) -> bool:
        """尝试重新连接微信，使用指数退避。

        Args:
            max_attempts: 最大重试次数。
            base_delay: 初始等待秒数，每次翻倍。

        Returns:
            True 表示重连成功，False 表示放弃。
        """
        self._connected = False
        self._main_window = None
        self._current_dialog = None

        for attempt in range(1, max_attempts + 1):
            delay = base_delay * (2 ** (attempt - 1))
            logger.info("重连微信 (%d/%d)，等待 %.1fs...", attempt, max_attempts, delay)
            time.sleep(delay)

            if not self.is_wechat_running():
                logger.warning("微信进程未运行，等待下次重试")
                continue

            try:
                self._main_window = Navigator.open_weixin(is_maximize=False)
                self._connected = True
                self._current_dialog = None
                self.cleanup_state()
                logger.info("微信重连成功 (第 %d 次尝试)", attempt)
                return True
            except Exception as e:
                logger.warning("重连失败 (%d/%d): %s", attempt, max_attempts, e)

        logger.error("微信重连失败，已达最大重试次数 %d", max_attempts)
        return False

    def cleanup_state(self) -> None:
        """清理残留状态（搜索栏、弹窗等）。

        注意：不能按 ESC，因为 ESC 会关闭微信聊天面板，导致会话列表消失。
        """
        self._current_dialog = None

    # ------------------------------------------------------------------
    # 消息发送
    # ------------------------------------------------------------------

    def send_message(
        self,
        chat_name: str,
        messages: list[str],
        at_members: list[str] | None = None,
        at_all: bool = False,
    ) -> dict:
        """向指定好友/群聊发送消息。

        Args:
            chat_name: 目标对话名称。
            messages: 消息内容列表。
            at_members: 群聊中需要 @ 的成员昵称。
            at_all: 是否 @所有人。

        Returns:
            dict: {"sent_count": int, "errors": list[str]}
        """
        self._ensure_connected()
        at_members = at_members or []
        sent_count = 0
        errors: list[str] = []
        start = time.time()

        with self._isolator.isolated():
            try:
                # 打开目标对话
                self.open_dialog(chat_name)

                # 获取编辑框
                edit_area = self._main_window.child_window(**_edits_ui.CurrentChatEdit)
                if not edit_area.exists(timeout=0.5):
                    raise SendMessageError(f"无法找到编辑框，可能不是正常好友: {chat_name}")

                # 逐条发送
                import pyautogui
                from pyweixin.WinSettings import SystemSettings

                if at_all:
                    from pyweixin.utils import At_all
                    At_all(self._main_window)

                if at_members:
                    from pyweixin.utils import At
                    At(self._main_window, at_members)

                for msg in messages:
                    try:
                        edit_area.click_input()
                        SystemSettings.copy_text_to_windowsclipboard(msg)
                        pyautogui.hotkey("ctrl", "v", _pause=False)
                        time.sleep(0.15)
                        pyautogui.hotkey("alt", "s", _pause=False)
                        time.sleep(0.15)
                        sent_count += 1
                    except Exception as e:
                        errors.append(f"发送第 {sent_count + 1} 条消息失败: {e}")
                        logger.error("发送消息失败: %s", e, exc_info=True)

            except (PywechatNoSuchFriendError, PywechatNotFriendError) as e:
                raise NoSuchFriendError(f"找不到好友: {chat_name}") from e
            except SendMessageError:
                raise
            except Exception as e:
                self.cleanup_state()
                raise WeChatOperationError(f"发送消息失败: {e}") from e

        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(
            "消息发送完成: chat=%s, sent=%d/%d, elapsed=%dms",
            chat_name, sent_count, len(messages), elapsed_ms,
        )
        return {"sent_count": sent_count, "errors": errors, "elapsed_ms": elapsed_ms}

    # ------------------------------------------------------------------
    # 消息拉取
    # ------------------------------------------------------------------

    def pull_messages(self, chat_name: str, count: int = 10) -> list[Message]:
        """获取指定对话的最近 N 条消息。

        Args:
            chat_name: 对话名称。
            count: 获取消息条数。

        Returns:
            Message 列表（从旧到新）。
        """
        self._ensure_connected()
        start = time.time()
        result: list[Message] = []

        with self._isolator.isolated():
            try:
                self.open_dialog(chat_name)
                chat_list = self._main_window.child_window(**_lists_ui.FriendChatList)
                if not chat_list.exists(timeout=0.5):
                    logger.warning("无法获取聊天列表: %s", chat_name)
                    return result

                # 检测群聊：没有视频聊天按钮 → 群聊
                video_call_btn = self._main_window.child_window(**_buttons_ui.VideoCallButton)
                chat_type = ChatType.GROUP if not video_call_btn.exists(timeout=0.2) else ChatType.PRIVATE

                items = chat_list.children(control_type="ListItem")
                if not items:
                    return result

                # 从最后一条开始向上遍历
                Tools.activate_chatList(chat_list)
                last_item = items[-1]
                result.append(self._parse_list_item(last_item, chat_name, chat_type))

                while len(result) < count:
                    chat_list.type_keys("{UP}")
                    selected = [
                        item for item in chat_list.children(control_type="ListItem")
                        if item.has_keyboard_focus()
                    ]
                    if not selected:
                        break
                    item = selected[0]
                    if item.class_name() == "mmui::ChatItemView":
                        continue  # 跳过系统消息（时间线）
                    result.append(self._parse_list_item(item, chat_name, chat_type))

                chat_list.type_keys("{END}")

            except Exception as e:
                self.cleanup_state()
                raise WeChatOperationError(f"拉取消息失败: {e}") from e

        # 反转为时间正序
        result.reverse()
        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(
            "消息拉取完成: chat=%s, count=%d, elapsed=%dms",
            chat_name, len(result), elapsed_ms,
        )
        return result

    # ------------------------------------------------------------------
    # 会话列表快照
    # ------------------------------------------------------------------

    def get_chat_list_snapshot(self) -> list[Session]:
        """快速获取当前聊天列表的会话快照（~35ms）。

        Returns:
            Session 列表。
        """
        self._ensure_connected()
        sessions: list[Session] = []

        with self._isolator.isolated():
            try:
                session_list = self._main_window.child_window(**_main_window_ui.ConversationList)
                if not session_list.exists(timeout=1.0):
                    logger.warning("会话列表不可见，可能不在聊天主界面")
                    return sessions

                items = session_list.children(control_type="ListItem")
                for item in items:
                    try:
                        auto_id = item.automation_id()
                        name = auto_id.replace(_SESSION_ITEM_PREFIX, "") if auto_id.startswith(_SESSION_ITEM_PREFIX) else auto_id
                        text = item.window_text()
                        sessions.append(Session(
                            name=name,
                            last_message=text,
                            last_time="",
                        ))
                    except Exception:
                        continue

            except Exception as e:
                logger.error("获取会话快照失败: %s", e, exc_info=True)

        return sessions

    # ------------------------------------------------------------------
    # 对话窗口操作
    # ------------------------------------------------------------------

    def open_dialog(self, chat_name: str) -> None:
        """打开指定对话窗口。

        如果当前已在目标对话则跳过。
        """
        self._ensure_connected()

        # 检查是否已在目标对话
        if self._current_dialog == chat_name:
            current_text = self._main_window.child_window(**_texts_ui.CurrentChatText)
            if current_text.exists(timeout=0.1) and current_text.window_text() == chat_name:
                return

        try:
            self._main_window = Navigator.open_dialog_window(
                friend=chat_name, is_maximize=False
            )
            self._current_dialog = chat_name
        except PywechatNoSuchFriendError:
            raise NoSuchFriendError(f"找不到好友: {chat_name}")
        except Exception as e:
            self.cleanup_state()
            raise DialogNotFoundError(f"打开对话失败: {chat_name} -> {e}") from e

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------

    def is_wechat_running(self) -> bool:
        """检查微信进程是否运行"""
        try:
            return Tools.is_weixin_running()
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _ensure_connected(self) -> None:
        if not self._connected or self._main_window is None:
            raise WeChatConnectionError("微信未连接，请先调用 connect()")

    def _parse_list_item(self, item, chat_name: str, chat_type: ChatType = ChatType.PRIVATE) -> Message:
        """将 pywechat ListItem 解析为 Message 模型"""
        text = item.window_text()
        class_name = item.class_name()
        runtime_id = str(item.element_info.runtime_id)
        msg_type = _classify_message(class_name, text)

        # 判断是否是自己发的消息
        is_self = False
        try:
            is_self = self._is_my_bubble(item)
        except Exception:
            pass

        # 提取发送者昵称（头像按钮的文本）
        sender_name: Optional[str] = None
        try:
            buttons = item.children()[0].children(control_type="Button")
            if buttons:
                sender_name = buttons[0].window_text() or None
        except Exception:
            pass

        return Message(
            id=runtime_id,
            chat_name=chat_name,
            chat_type=chat_type,
            content=text,
            message_type=msg_type,
            is_self=is_self,
            timestamp=datetime.now(tz=timezone.utc),
            sender_name=sender_name,
            raw_class_name=class_name,
        )

    def _is_my_bubble(self, item) -> bool:
        """判断消息是否是自己发的（基于气泡位置）"""
        try:
            rect = item.rectangle()
            parent = item.parent()
            parent_rect = parent.rectangle()
            center_x = (rect.left + rect.right) / 2
            parent_center_x = (parent_rect.left + parent_rect.right) / 2
            return center_x > parent_center_x
        except Exception:
            return False
