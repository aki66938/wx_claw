"""wx_claw 配置加载 — YAML → Pydantic 模型

唯一的配置定义点，所有可变行为通过此处控制。
"""

from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 配置模型
# ---------------------------------------------------------------------------

class ServerConfig(BaseModel):
    """FastAPI 服务器配置"""
    host: str = Field(default="127.0.0.1", description="监听地址")
    port: int = Field(default=18790, description="监听端口")


class MongoConfig(BaseModel):
    """MongoDB 连接配置"""
    uri: str = Field(default="mongodb://localhost:27017", description="MongoDB 连接 URI")
    db_name: str = Field(default="wx_claw", description="数据库名称")


class PollerConfig(BaseModel):
    """消息轮询配置"""
    interval: float = Field(default=0.5, description="轮询间隔（秒）")
    mode: str = Field(default="light", description="轮询模式: light | deep")


class SenderConfig(BaseModel):
    """消息发送配置"""
    send_delay: float = Field(default=0.3, description="消息发送间隔（秒），不低于 0.2")
    batch_size: int = Field(default=5, description="单次批量发送上限")


class LogConfig(BaseModel):
    """日志配置"""
    dir: str = Field(default="log", description="日志文件目录")
    debug: bool = Field(default=False, description="是否开启 DEBUG 日志")
    retention_days: int = Field(default=30, description="MongoDB 日志保留天数")


class WeChatConfig(BaseModel):
    """微信操控配置"""
    process_name: str = Field(default="WeChat.exe", description="微信进程名")
    virtual_desktop: bool = Field(default=True, description="是否使用虚拟桌面隔离")


class OpenClawConfig(BaseModel):
    """OpenClaw 集成配置"""
    enabled: bool = Field(default=False, description="是否启用 OpenClaw 集成")
    ws_url: Optional[str] = Field(default=None, description="OpenClaw WebSocket 地址")


class WxClawConfig(BaseModel):
    """wx_claw 顶层配置"""
    server: ServerConfig = Field(default_factory=ServerConfig)
    mongo: MongoConfig = Field(default_factory=MongoConfig)
    poller: PollerConfig = Field(default_factory=PollerConfig)
    sender: SenderConfig = Field(default_factory=SenderConfig)
    log: LogConfig = Field(default_factory=LogConfig)
    wechat: WeChatConfig = Field(default_factory=WeChatConfig)
    openclaw: OpenClawConfig = Field(default_factory=OpenClawConfig)


# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------

def load_config(path: str = "config.yaml") -> WxClawConfig:
    """从 YAML 文件加载配置，缺失字段使用默认值。

    Args:
        path: YAML 配置文件路径，相对于工作目录。

    Returns:
        解析后的 WxClawConfig 实例。
    """
    config_path = Path(path)
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return WxClawConfig(**raw)
    return WxClawConfig()
