"""画像查询路由

GET /api/profiles/user/{contact_id}  — 获取用户画像
GET /api/profiles/group/{group_id}   — 获取群画像
"""

import logging

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_profile_repo
from app.db.repos.profile_repo import ProfileRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/profiles", tags=["画像"])


@router.get(
    "/user/{contact_id}",
    summary="获取用户画像",
    description="返回用户的互动统计、消息类型分布、活跃时段等画像数据。",
)
async def get_user_profile(
    contact_id: str,
    repo: ProfileRepository = Depends(get_profile_repo),
) -> dict:
    profile = repo.get_user_profile(contact_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"用户画像 '{contact_id}' 不存在")
    profile["_id"] = str(profile["_id"])
    return profile


@router.get(
    "/group/{group_id}",
    summary="获取群画像",
    description="返回群的消息统计、活跃成员排名、每日消息数等画像数据。",
)
async def get_group_profile(
    group_id: str,
    repo: ProfileRepository = Depends(get_profile_repo),
) -> dict:
    profile = repo.get_group_profile(group_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"群画像 '{group_id}' 不存在")
    profile["_id"] = str(profile["_id"])
    return profile
