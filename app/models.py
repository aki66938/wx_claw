"""wx_claw 所有 Pydantic 数据模型

消息类型映射表（class_name → MessageType）只在此处定义一次（DRY）。
"""

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------

class MessageType(str, Enum):
    """消息类型"""
    TEXT = "text"
    FILE = "file"
    IMAGE = "image"
    VIDEO = "video"
    LINK = "link"
    SYSTEM = "system"
    RED_PACKET = "red_packet"
    UNKNOWN = "unknown"


class ChatType(str, Enum):
    """对话类型"""
    PRIVATE = "private"
    GROUP = "group"


# ---------------------------------------------------------------------------
# 消息类型识别映射（唯一定义点）
# ---------------------------------------------------------------------------

CLASS_NAME_TO_MESSAGE_TYPE: dict[str, MessageType] = {
    "mmui::ChatTextItemView": MessageType.TEXT,
    "mmui::ChatItemView": MessageType.SYSTEM,
}

BUBBLE_TEXT_RULES: list[tuple[str, MessageType]] = [
    ("[链接]", MessageType.LINK),
    ("文件", MessageType.FILE),
    ("微信红包", MessageType.RED_PACKET),
]

REFER_TEXT_RULES: list[tuple[str, MessageType]] = [
    ("图片", MessageType.IMAGE),
    ("视频", MessageType.VIDEO),
]


# ---------------------------------------------------------------------------
# 消息模型
# ---------------------------------------------------------------------------

class Message(BaseModel):
    """单条消息"""
    id: str = Field(..., description="消息唯一标识（基于 runtime_id 生成）")
    chat_name: str = Field(..., description="对话名称（好友备注或群名）")
    chat_type: ChatType = Field(..., description="对话类型")
    content: str = Field(..., description="消息文本内容")
    message_type: MessageType = Field(..., description="消息类型")
    is_self: bool = Field(..., description="是否是自己发送的")
    timestamp: datetime = Field(..., description="检测到消息的时间")
    sender_name: Optional[str] = Field(default=None, description="群聊中的发送者昵称")
    raw_class_name: Optional[str] = Field(default=None, description="原始 UI 控件 class_name（调试用）")


class IncomingMessage(BaseModel):
    """从微信接收到的新消息（WebSocket 推送）"""
    event: Literal["new_message"] = Field(default="new_message", description="事件类型")
    data: Message = Field(..., description="消息数据")


# ---------------------------------------------------------------------------
# 发送消息
# ---------------------------------------------------------------------------

class SendMessageRequest(BaseModel):
    """发送消息请求"""
    chat_name: str = Field(..., description="目标对话名称（好友昵称或群名）")
    messages: list[str] = Field(..., description="要发送的消息列表，按顺序发送")
    at_members: list[str] = Field(default_factory=list, description="群聊中需要 @ 的成员昵称")
    at_all: bool = Field(default=False, description="是否 @所有人")


class SendMessageResponse(BaseModel):
    """发送消息响应"""
    ok: bool = Field(..., description="是否全部发送成功")
    chat_name: str = Field(..., description="目标对话名称")
    sent_count: int = Field(..., description="成功发送的条数")
    elapsed_ms: int = Field(..., description="总耗时（毫秒）")
    errors: list[str] = Field(default_factory=list, description="错误信息列表")


# ---------------------------------------------------------------------------
# 会话模型
# ---------------------------------------------------------------------------

class Session(BaseModel):
    """会话列表中的一个会话"""
    name: str = Field(..., description="好友/群聊名称")
    last_message: str = Field(default="", description="最后一条消息内容")
    last_time: str = Field(default="", description="最后消息时间")
    unread_count: int = Field(default=0, description="未读消息数")
    is_pinned: bool = Field(default=False, description="是否置顶")
    is_muted: bool = Field(default=False, description="是否免打扰")


class SessionListResponse(BaseModel):
    """会话列表响应"""
    sessions: list[Session] = Field(..., description="会话列表")
    total: int = Field(..., description="会话总数")


# ---------------------------------------------------------------------------
# 状态模型
# ---------------------------------------------------------------------------

class BotStatus(BaseModel):
    """机器人状态"""
    wechat_running: bool = Field(..., description="微信进程是否运行")
    connected: bool = Field(..., description="是否已连接微信窗口")
    current_dialog: Optional[str] = Field(default=None, description="当前打开的对话")
    monitoring: list[str] = Field(default_factory=list, description="正在监听的对话列表")
    uptime_seconds: float = Field(..., description="运行时长（秒）")
    version: str = Field(..., description="框架版本")


class PollerStatus(BaseModel):
    """轮询器状态"""
    running: bool = Field(..., description="轮询器是否运行中")
    poll_interval: float = Field(..., description="轮询间隔（秒）")
    monitored_chats: list[str] = Field(default_factory=list, description="监控的对话列表")
    total_messages_detected: int = Field(default=0, description="累计检测到的消息数")
    last_poll_time: Optional[datetime] = Field(default=None, description="最后一次轮询时间")
    last_poll_duration_ms: int = Field(default=0, description="最后一次轮询耗时（毫秒）")


# ---------------------------------------------------------------------------
# 联系人模型
# ---------------------------------------------------------------------------

class Contact(BaseModel):
    """好友/联系人"""
    name: str = Field(..., description="好友昵称或备注")
    wxid: Optional[str] = Field(default=None, description="微信号")
    remark: Optional[str] = Field(default=None, description="备注名")
    region: Optional[str] = Field(default=None, description="地区")
    signature: Optional[str] = Field(default=None, description="个性签名")
    tags: list[str] = Field(default_factory=list, description="标签列表")


class ContactListResponse(BaseModel):
    """联系人列表响应"""
    contacts: list[Contact] = Field(..., description="联系人列表")
    total: int = Field(..., description="联系人总数")


# ---------------------------------------------------------------------------
# 监控配置
# ---------------------------------------------------------------------------

class MonitorRequest(BaseModel):
    """启动/更新消息监控请求"""
    chat_names: list[str] = Field(..., description="需要监控的对话名称列表")


class MonitorResponse(BaseModel):
    """监控配置响应"""
    ok: bool = Field(..., description="是否配置成功")
    monitoring: list[str] = Field(..., description="当前监控的对话列表")


# ---------------------------------------------------------------------------
# 通用响应
# ---------------------------------------------------------------------------

class ErrorResponse(BaseModel):
    """错误响应"""
    ok: bool = Field(default=False, description="始终为 false")
    error: str = Field(..., description="错误信息")
    detail: Optional[str] = Field(default=None, description="详细错误描述")


class HealthResponse(BaseModel):
    """健康检查响应"""
    status: str = Field(default="ok", description="服务状态")
    version: str = Field(..., description="框架版本")
