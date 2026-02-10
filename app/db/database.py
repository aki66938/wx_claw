"""MongoDB 连接管理

唯一允许 import pymongo 的入口之一（db/ 目录内）。
负责连接生命周期、索引创建、健康检查。
"""

import logging
from typing import Optional

from pymongo import MongoClient
from pymongo.database import Database as MongoDatabase
from pymongo.errors import ConnectionFailure

from app.config import MongoConfig
from app.exceptions import DatabaseConnectionError

logger = logging.getLogger(__name__)


class Database:
    """MongoDB 连接管理器

    生命周期：
        1. __init__(config) — 保存配置，不立即连接
        2. connect()        — 建立连接 + 创建索引
        3. close()          — 关闭连接
    """

    def __init__(self, config: MongoConfig) -> None:
        self._config = config
        self._client: Optional[MongoClient] = None
        self._db: Optional[MongoDatabase] = None

    @property
    def client(self) -> MongoClient:
        """获取 MongoClient 实例（日志系统需要）"""
        if self._client is None:
            raise DatabaseConnectionError("MongoDB 未连接，请先调用 connect()")
        return self._client

    @property
    def db(self) -> MongoDatabase:
        """获取数据库实例"""
        if self._db is None:
            raise DatabaseConnectionError("MongoDB 未连接，请先调用 connect()")
        return self._db

    def connect(self) -> None:
        """建立 MongoDB 连接并创建索引"""
        logger.info("正在连接 MongoDB: %s", self._config.uri)
        try:
            self._client = MongoClient(
                self._config.uri,
                serverSelectionTimeoutMS=5000,
            )
            # 验证连接
            self._client.admin.command("ping")
            self._db = self._client[self._config.db_name]
            logger.info("MongoDB 连接成功: database=%s", self._config.db_name)
            self._ensure_indexes()
        except ConnectionFailure as e:
            raise DatabaseConnectionError(f"MongoDB 连接失败: {e}") from e

    def _ensure_indexes(self) -> None:
        """创建所有集合的索引（幂等操作）"""
        db = self.db

        # contacts
        db.contacts.create_index("name", unique=True)

        # groups
        db.groups.create_index("name", unique=True)

        # conversations
        db.conversations.create_index("chat_name", unique=True)

        # user_profiles — 使用 _id 做主键，无需额外唯一索引
        # group_profiles — 使用 _id 做主键，无需额外唯一索引

        # message_logs — TTL 90 天
        db.message_logs.create_index("chat_name")
        db.message_logs.create_index(
            "created_at", expireAfterSeconds=90 * 24 * 3600
        )

        # app_logs — TTL 30 天
        db.app_logs.create_index(
            "created_at", expireAfterSeconds=30 * 24 * 3600
        )
        db.app_logs.create_index([("level", 1), ("timestamp", -1)])
        db.app_logs.create_index([("module", 1), ("timestamp", -1)])

        logger.info("MongoDB 索引创建完成")

    def is_connected(self) -> bool:
        """检查连接是否可用"""
        if self._client is None:
            return False
        try:
            self._client.admin.command("ping")
            return True
        except ConnectionFailure:
            return False

    def close(self) -> None:
        """关闭 MongoDB 连接"""
        if self._client is not None:
            self._client.close()
            self._client = None
            self._db = None
            logger.info("MongoDB 连接已关闭")
