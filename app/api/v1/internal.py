from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import verify_internal_secret
from app.schemas.internal import (
    AttendanceReportResponse,
    BotContextResponse,
    BridgeLinkItem,
    BridgeLinksListResponse,
    BridgeLinksSaveRequest,
    DutyUndoRequest,
    DutyUndoResponse,
    VkNamesUsersResponse,
)
from app.services.internal_service import InternalSrv
from app.services.websocket_service import WebSocketService

router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    dependencies=[Depends(verify_internal_secret)],
)


@router.post("/broadcast_duties")
async def internal_broadcast_duties() -> dict[str, str]:
    await WebSocketService.broadcast_duties()
    return {"status": "ok"}


@router.get("/bot/context", response_model=BotContextResponse)
async def get_bot_context(service: InternalSrv) -> BotContextResponse:
    return await service.get_bot_context()


@router.get("/reports/attendance", response_model=AttendanceReportResponse)
async def get_attendance_report(
    year: int,
    month: int,
    tg_user_id: int,
    service: InternalSrv,
    group_id: int | None = None,
) -> AttendanceReportResponse:
    return await service.get_attendance_report(year, month, tg_user_id, group_id)


@router.get("/bot/vk-names", response_model=VkNamesUsersResponse)
async def get_vk_names_users(
    tg_user_id: int,
    service: InternalSrv,
    tg_chat_id: int | None = None,
) -> VkNamesUsersResponse:
    return await service.get_vk_names_users(tg_user_id, tg_chat_id)


@router.post("/duties/undo", response_model=DutyUndoResponse)
async def undo_duties(
    body: DutyUndoRequest,
    service: InternalSrv,
) -> DutyUndoResponse:
    return await service.undo_duties(body.undo_id, body.tg_user_id)


@router.post("/bridge/links")
async def save_bridge_links(
    body: BridgeLinksSaveRequest,
    service: InternalSrv,
) -> dict[str, str]:
    return await service.save_bridge_links(body.tg_msg_ids, body.vk_msg_id)


@router.get("/bridge/links", response_model=BridgeLinksListResponse)
async def get_bridge_links_for_clear(
    from_tg_msg_id: int,
    tg_user_id: int,
    tg_chat_id: int,
    service: InternalSrv,
) -> BridgeLinksListResponse:
    return await service.get_bridge_links_for_clear(
        from_tg_msg_id, tg_user_id, tg_chat_id
    )


@router.get("/bridge/by-tg/{tg_msg_id}", response_model=BridgeLinkItem)
async def get_vk_by_tg(
    tg_msg_id: int,
    service: InternalSrv,
) -> BridgeLinkItem:
    return await service.get_vk_by_tg(tg_msg_id)


@router.get("/bridge/by-vk/{vk_msg_id}", response_model=BridgeLinkItem)
async def get_tg_by_vk(
    vk_msg_id: int,
    service: InternalSrv,
) -> BridgeLinkItem:
    return await service.get_tg_by_vk(vk_msg_id)
