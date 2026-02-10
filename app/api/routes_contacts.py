"""联系人 & 群聊相关路由

GET  /api/contacts         — 获取联系人列表
GET  /api/contacts/{name}  — 获取单个联系人
GET  /api/groups            — 获取群聊列表
GET  /api/groups/{name}     — 获取单个群聊
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import get_contact_repo, get_group_repo
from app.db.repos.contact_repo import ContactRepository
from app.db.repos.group_repo import GroupRepository

logger = logging.getLogger(__name__)

router = APIRouter(tags=["联系人"])


@router.get(
    "/api/contacts",
    summary="获取联系人列表",
    description="从 MongoDB 获取所有联系人，可按类型过滤（personal / official / enterprise）。",
)
async def list_contacts(
    contact_type: Optional[str] = Query(default=None, description="联系人类型过滤"),
    repo: ContactRepository = Depends(get_contact_repo),
) -> dict:
    contacts = repo.get_all(contact_type=contact_type)
    for c in contacts:
        c["_id"] = str(c["_id"])
    return {"contacts": contacts, "total": len(contacts)}


@router.get(
    "/api/contacts/{chat_name}",
    summary="获取单个联系人",
    description="按 chat_name 查找联系人详情。",
)
async def get_contact(
    chat_name: str,
    repo: ContactRepository = Depends(get_contact_repo),
) -> dict:
    contact = repo.get_by_chat_name(chat_name)
    if contact is None:
        raise HTTPException(status_code=404, detail=f"联系人 '{chat_name}' 不存在")
    contact["_id"] = str(contact["_id"])
    return contact


@router.get(
    "/api/groups",
    summary="获取群聊列表",
    description="从 MongoDB 获取所有群聊信息。",
)
async def list_groups(
    repo: GroupRepository = Depends(get_group_repo),
) -> dict:
    groups = repo.get_all()
    for g in groups:
        g["_id"] = str(g["_id"])
    return {"groups": groups, "total": len(groups)}


@router.get(
    "/api/groups/{group_name}",
    summary="获取单个群聊",
    description="按群名查找群聊详情（含成员列表）。",
)
async def get_group(
    group_name: str,
    repo: GroupRepository = Depends(get_group_repo),
) -> dict:
    group = repo.get_by_name(group_name)
    if group is None:
        raise HTTPException(status_code=404, detail=f"群聊 '{group_name}' 不存在")
    group["_id"] = str(group["_id"])
    return group
