"""状态与健康检查路由

GET /api/health  — 健康检查
GET /api/status  — 机器人详细状态（Phase 2 实现）
"""

import logging

from fastapi import APIRouter

from app import __version__
from app.models import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["状态"])


@router.get(
    "/api/health",
    summary="健康检查",
    description="返回服务运行状态和版本号，用于监控和负载均衡探针",
    response_model=HealthResponse,
)
async def health_check() -> HealthResponse:
    return HealthResponse(version=__version__)
