"""PyWeChat UI 自动化适配器

将 pywechat (pywinauto) 的 GUI 操控封装为 MessageTransport 接口实现。
这是当前唯一的适配器，未来可替换为 hook / API 方案。

所有 pywechat 依赖仅存在于此文件和 controller/ 目录中。
"""

import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.config import WeChatConfig
from app.exceptions import (
    DialogNotFoundError,
    NoSuchFriendError,
    SendMessageError,
    WeChatConnectionError,
    WeChatNotRunningError,
    WeChatOperationError,
)
from app.models import ChatType, Message, MessageType, Session
from app.transport.base import MessageTransport

logger = logging.getLogger(__name__)

# 将 pywechat 加入 sys.path（仓库根目录下的 pywechat/）
_PYWECHAT_PATH = str(Path(__file__).resolve().parents[2] / "pywechat")
if _PYWECHAT_PATH not in sys.path:
    sys.path.insert(0, _PYWECHAT_PATH)

from pyweixin.WeChatTools import Navigator, Tools  # noqa: E402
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


class PyWeChatAdapter(MessageTransport):
    """pywechat UI 自动化适配器。

    通过 pywinauto 操控微信 PC 客户端的 GUI 实现消息收发。

    限制：
      - 仅支持文本发送，不支持图片/文件发送（pywechat 支持但未封装）
      - 接收端只能获取文本内容，图片/表情仅返回类型标记
      - 需要微信窗口可见且在当前桌面
    """

    def __init__(self, config: WeChatConfig) -> None:
        self._config = config
        self._main_window = None
        self._connected = False
        self._current_dialog: Optional[str] = None
        self._start_time: Optional[float] = None

    # ------------------------------------------------------------------
    # 连接管理
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def uptime_seconds(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    @property
    def current_dialog(self) -> Optional[str]:
        return self._current_dialog

    def connect(self) -> None:
        logger.info("正在连接微信...")
        if not Tools.is_weixin_running():
            raise WeChatNotRunningError("微信进程未运行，请先启动微信并登录")

        try:
            GlobalConfig.is_maximize = False
            GlobalConfig.close_weixin = False
            GlobalConfig.send_delay = self._config.send_delay if hasattr(self._config, "send_delay") else 0.3

            self._main_window = Navigator.open_weixin(is_maximize=False)
            self._connected = True
            self._start_time = time.time()
            self._current_dialog = None
            logger.info("微信连接成功")
        except Exception as e:
            raise WeChatConnectionError(f"连接微信失败: {e}") from e

    def disconnect(self) -> None:
        self._main_window = None
        self._connected = False
        self._current_dialog = None
        self._start_time = None
        logger.info("微信连接已断开")

    def reconnect(self, max_attempts: int = 5, base_delay: float = 2.0) -> bool:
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
                logger.info("微信重连成功 (第 %d 次尝试)", attempt)
                return True
            except Exception as e:
                logger.warning("重连失败 (%d/%d): %s", attempt, max_attempts, e)

        logger.error("微信重连失败，已达最大重试次数 %d", max_attempts)
        return False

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
        self._ensure_connected()
        at_members = at_members or []
        sent_count = 0
        errors: list[str] = []
        start = time.time()

        try:
            self._open_dialog(chat_name)

            edit_area = self._main_window.child_window(**_edits_ui.CurrentChatEdit)
            if not edit_area.exists(timeout=0.5):
                raise SendMessageError(f"无法找到编辑框，可能不是正常好友: {chat_name}")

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
            self._current_dialog = None
            raise WeChatOperationError(f"发送消息失败: {e}") from e

        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(
            "消息发送完成: chat=%s, sent=%d/%d, elapsed=%dms",
            chat_name, sent_count, len(messages), elapsed_ms,
        )
        return {"sent_count": sent_count, "errors": errors, "elapsed_ms": elapsed_ms}

    # ------------------------------------------------------------------
    # 消息接收
    # ------------------------------------------------------------------

    def get_chat_list_snapshot(self) -> list[Session]:
        self._ensure_connected()
        sessions: list[Session] = []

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

    def pull_messages(self, chat_name: str, count: int = 10) -> list[Message]:
        self._ensure_connected()
        start = time.time()
        result: list[Message] = []

        try:
            self._open_dialog(chat_name)
            chat_list = self._main_window.child_window(**_lists_ui.FriendChatList)
            if not chat_list.exists(timeout=0.5):
                logger.warning("无法获取聊天列表: %s", chat_name)
                return result

            video_call_btn = self._main_window.child_window(**_buttons_ui.VideoCallButton)
            chat_type = ChatType.GROUP if not video_call_btn.exists(timeout=0.2) else ChatType.PRIVATE

            items = chat_list.children(control_type="ListItem")
            if not items:
                return result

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
                    continue
                result.append(self._parse_list_item(item, chat_name, chat_type))

            chat_list.type_keys("{END}")

        except Exception as e:
            self._current_dialog = None
            raise WeChatOperationError(f"拉取消息失败: {e}") from e

        result.reverse()
        elapsed_ms = int((time.time() - start) * 1000)
        logger.info(
            "消息拉取完成: chat=%s, count=%d, elapsed=%dms",
            chat_name, len(result), elapsed_ms,
        )
        return result

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------

    def is_wechat_running(self) -> bool:
        try:
            return Tools.is_weixin_running()
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 能力声明
    # ------------------------------------------------------------------

    @property
    def capabilities(self) -> dict[str, bool]:
        return {
            "send_text": True,
            "send_file": False,      # pywechat 支持但未封装
            "send_image": False,     # pywechat 支持但未封装
            "receive_text": True,
            "receive_image": False,  # 只能获取 [图片] 标记
            "receive_file": False,   # 只能获取文件名
            "snapshot_polling": True,
            "deep_pull": True,
        }

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _ensure_connected(self) -> None:
        if not self._connected or self._main_window is None:
            raise WeChatConnectionError("微信未连接，请先调用 connect()")

    def _open_dialog(self, chat_name: str) -> None:
        """打开指定对话窗口"""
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
            self._current_dialog = None
            raise DialogNotFoundError(f"打开对话失败: {chat_name} -> {e}") from e

    def _parse_list_item(self, item, chat_name: str, chat_type: ChatType = ChatType.PRIVATE) -> Message:
        """将 pywechat ListItem 解析为 Message 模型"""
        text = item.window_text()
        class_name = item.class_name()
        runtime_id = str(item.element_info.runtime_id)
        msg_type = _classify_message(class_name, text)

        is_self = False
        try:
            is_self = self._is_my_bubble(item)
        except Exception:
            pass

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

    @staticmethod
    def _is_my_bubble(item) -> bool:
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
